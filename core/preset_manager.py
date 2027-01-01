"""
预设管理器
负责预设的CRUD操作、持久化和词条库加载
"""

import json
import os
import re
import uuid
from copy import copy
import tempfile
from pathlib import Path
from typing import Dict, List, Optional
from core.utils.storage import write_atomic
from core.utils import get_resource_path, get_user_data_path, log_debug
from core.relic_scoring import POSITIVE_TIERS, NEGATIVE_TIERS



_MAX_PRESET_BYTES = 10 * 1024 * 1024
_LOADOUT_CATALOG_VERSION = 6
_LOADOUT_DEFAULTS = 'data/default_presets.json'
_SCREENING_CATALOG_VERSION = 4
_SCREENING_DEFAULTS = 'data/default_screening_presets.json'
_SHOP_DEFAULTS = 'data/default_shop_presets.json'
# 旧版本完整配对只作迁移比对，不能用于新建、恢复或导入预设。
_MIGRATION_V3 = 'data/preset_migration_v3.json'

# 预设类型常量
PRESET_TYPE_NORMAL_WHITELIST = "normal_whitelist"
PRESET_TYPE_DEEPNIGHT_WHITELIST = "deepnight_whitelist"
PRESET_TYPE_DEEPNIGHT_BLACKLIST = "deepnight_blacklist"


def _commit(manager, **changes):
    """仅替换已复制的字段；写文件期间所有读者仍看到原来的规则。"""
    staged = copy(manager)
    for key, value in changes.items():
        setattr(staged, key, value)
    try:
        staged.save_presets()
    except (TypeError, ValueError) as exc:
        raise OSError(f"预设写入失败：{exc}") from exc
    for key, value in changes.items():
        setattr(manager, key, value)


def commit_dedicated(manager, mode, presets):
    if mode not in ("normal", "deepnight"):
        raise ValueError("未知遗物模式")
    field = 'normal_dedicated' if mode == 'normal' else 'deepnight_whitelist_dedicated'
    _commit(manager, **{field: presets})


def set_all_active(manager, mode, active):
    presets = manager.get_dedicated_presets(mode)
    if not any(p.get('is_active', True) != active for p in presets.values()):
        return False
    updated = {key: dict(p, is_active=active) for key, p in presets.items()}
    commit_dedicated(manager, mode, updated)
    # 已展开的卡片仍持有原记录引用，提交后再同步。
    for preset in presets.values():
        preset['is_active'] = active
    return True


class PresetManager:
    """预设管理器"""

    @classmethod
    def _screening_default(cls, path):
        """可选的本地筛选初始副本；绝不把配装库作为其缺失时的替代品。"""
        path = Path(path)
        directory = path.parent / 'screening_defaults'
        if not directory.exists() or path.name not in ('presets_shop.json', 'presets_repo.json'):
            return None
        source = directory / path.name
        if not source.is_file():
            raise ValueError(f"缺少筛选初始预设：{source.name}")
        data = cls._read_document(source)
        scope = path.stem.removeprefix('presets_')
        if data.get('_preset_scope') not in (None, scope) or not cls._is_screening(data):
            raise ValueError(f"筛选初始预设用途不符：{source.name}")
        return data

    @classmethod
    def for_pages(cls, data_dir="data", *, separate=False):
        """新装使用两套独立的筛选规则；不主动拆分已编辑的旧共享库。"""
        paths = {scope: Path(get_user_data_path(os.path.join(data_dir, f"presets_{scope}.json")))
                 for scope in ("shop", "repo")}
        missing = [scope for scope, path in paths.items() if not path.exists()]
        directory = paths["shop"].parent
        pinned = (directory / 'screening_defaults').exists()
        if not missing:
            return cls(data_dir, scope="shop"), cls(data_dir, scope="repo")

        # 两份都能写入并读回后才发布。失败仅回收本次创建且仍指向暂存文件的路径。
        legacy = directory / "presets.json"
        seed = cls._read_document(legacy) if not pinned and legacy.exists() else None
        if seed is not None:
            if seed.get('_preset_scope') is not None:
                raise ValueError("共享预设的用途标记不正确")
            if cls._is_old_factory(seed):
                seed = None  # 旧共享文件原样保留，筛选分别从各自的内置库初始化。
            elif len(missing) == 2 and not separate:
                shared = cls(data_dir)
                return shared, shared
        with tempfile.TemporaryDirectory(dir=directory, prefix=".split-") as staging:
            staged = {}
            for scope in missing:
                path = Path(staging) / paths[scope].name
                initial = cls._screening_default(paths[scope]) if pinned else seed
                if initial is not None:
                    cls._write_document(str(path), initial, overwrite=False)
                cls(staging, scope=scope)
                staged[scope] = path
            created = []
            try:
                for scope, source in staged.items():
                    target = paths[scope]
                    try:
                        os.link(source, target)
                    except FileExistsError:
                        continue  # 并发创建的文件由原作者拥有，不覆盖。
                    created.append((source, target))
                return cls(data_dir, scope="shop"), cls(data_dir, scope="repo")
            except Exception:
                for source, target in created:
                    if target.exists() and not target.is_symlink() and target.samefile(source):
                        target.unlink()
                raise

    @classmethod
    def for_loadout(cls, shop, repo):
        """首次分离原有分级；以后配装流派的任何修改均不影响自动筛选。"""
        target = Path(get_user_data_path(repo.data_dir)) / 'presets_loadout.json'
        if not target.exists():
            source = target.with_name('presets.json') if repo.screening_only else Path(repo.presets_file)
            seed = cls._read_document(source) if source.exists() else None
            source_scope = None if repo.screening_only else repo.scope
            if seed and (cls._is_screening(seed) or seed.get('_preset_scope') not in (None, source_scope)):
                if not repo.screening_only:
                    raise ValueError('仓库预设已更改，请重新加载后再拆分配装库')
                seed = None
            if seed is None:
                seed = cls._bundled_defaults('loadout')
            else:
                cls._upgrade_loadout(seed, target)
            seed.pop('scoring', None)  # 评分权重仍由当前设置管理。
            seed['_preset_scope'] = 'loadout'
            cls._write_document(target, seed, overwrite=False)
        return cls(repo.data_dir, scope='loadout')

    @classmethod
    def _bundled_defaults(cls, scope):
        loadout = scope == 'loadout'
        # 旧共享库手动恢复时使用仓库规则。新安装始终分开，商店普通模式的必须组不同。
        factory = scope or 'repo'
        path = {'loadout': _LOADOUT_DEFAULTS, 'repo': _SCREENING_DEFAULTS, 'shop': _SHOP_DEFAULTS}[factory]
        data = cls._read_document(get_resource_path(path))
        if data.get('_preset_scope') != factory or cls._is_screening(data) != (not loadout):
            raise ValueError('内置预设用途错误，请检查安装文件')
        # 仅内置目录必须完整配对。个人库允许单边预设及旧版 ID。
        normal, deep = data['normal_dedicated'], data['deepnight_whitelist_dedicated']
        if not normal or len(normal) != len(deep):
            raise ValueError('内置普通和深夜预设不完整，请检查安装文件')
        for nid, preset in normal.items():
            did = nid.removesuffix('_normal') + '_deepnight'
            if (not nid.endswith('_normal') or preset.get('id') != nid or not preset.get('name')
                    or deep.get(did, {}).get('id') != did or deep[did].get('name') != preset['name']):
                raise ValueError('内置普通和深夜预设不匹配，请检查安装文件')
        data.pop('scoring', None)
        if loadout:
            data['default_catalog_version'] = _LOADOUT_CATALOG_VERSION
        else:
            cls._validate_screening_defaults(data, factory)
        if scope is None:
            data.pop('_preset_scope')
        return data

    @staticmethod
    def _validate_screening_defaults(data, scope):
        # 只校验随程序发布的版本。缺失的启用标记会被旧编辑器当作启用，不能静默接收。
        if data.get('default_catalog_version') != _SCREENING_CATALOG_VERSION or not data.get('_screening_only'):
            raise ValueError('内置筛选目录不匹配，请检查安装文件')
        for key in ('normal_general', 'deepnight_general', 'deepnight_blacklist'):
            general = data[key]
            if not general or not general.get('is_active') or not general['affixes']:
                raise ValueError('内置通用预设或黑名单缺失，请检查安装文件')
        for field, enabled in (('normal_dedicated', 17 if scope == 'shop' else 24),
                               ('deepnight_whitelist_dedicated', 24)):
            rules = data[field].values()
            if (len(rules) != 75 or any('is_active' not in rule for rule in rules)
                    or sum(rule['is_active'] for rule in rules) != enabled):
                raise ValueError('内置筛选目录或启用状态不匹配，请检查安装文件')
            for rule in rules:
                groups = rule.get('required_affix_groups')
                if (not groups or [word for group in groups for word in group] != rule.get('required_affixes')
                        or not set(rule['required_affixes']) <= set(rule['affixes'])
                        or any(key in rule for key in ('affix_tiers', 'negative_tiers', 'official_scores'))):
                    raise ValueError('内置筛选必须组或词条配置错误，请检查安装文件')

    @classmethod
    def _legacy_reference(cls):
        data = cls._read_document(get_resource_path(_MIGRATION_V3), migration=True)
        normal, deep = data['normal_dedicated'], data['deepnight_whitelist_dedicated']
        if (len(normal) != 222 or len(deep) != len(normal)
                or any(nid.removesuffix('_normal') + '_deepnight' not in deep for nid in normal)):
            raise ValueError('旧版迁移对照表不完整，请检查安装文件')
        return data

    @classmethod
    def _is_old_factory(cls, data):
        # 仅迁移 v1.0.0 / rc.1 原封未动的内置库。即使只调整了顺序也视为用户编辑。
        if (data.get('default_catalog_version', 3) != 3 or cls._is_screening(data)
                or len(data['normal_dedicated']) != 222 or len(data['deepnight_whitelist_dedicated']) != 222):
            return False
        original = cls._legacy_reference()
        body = {k: v for k, v in data.items() if k not in ('_preset_scope', 'default_catalog_version')}
        return body == original and all(list(body[key]) == list(original[key]) for key in
                                        ('normal_dedicated', 'deepnight_whitelist_dedicated'))

    @staticmethod
    def _split_raider(data, factory):
        """保留拳套原 ID、分级和所有外部引用；只对完整且可识别的旧配对迁移。"""
        halves = (('normal_dedicated', 'normal'), ('deepnight_whitelist_dedicated', 'deepnight'))
        for section, mode in halves:
            records = data[section]
            key = 'build_R07_' + mode
            if (records.get(key, {}).get('id') != key or
                    records[key].get('name') != '无赖｜拳头肉赖' or
                    'build_R07_guard_' + mode in records or
                    any(p.get('name') in ('无赖｜减伤', '无赖｜拳套减伤') for p in records.values())):
                return  # 同名自建、单边改名或 ID 冲突：不覆盖，也不拼接两套不同来源的预设。
        for section, mode in halves:
            merged = {}
            for key, record in data[section].items():
                if key == 'build_R07_' + mode:
                    new_key = 'build_R07_guard_' + mode
                    merged[new_key] = factory[section][new_key]
                    record = dict(record, name=factory[section][key]['name'])
                merged[key] = record
            data[section] = merged

    @staticmethod
    def _add_wylder_fist(data, factory):
        """补充独立的拳套流派；不替换肉追，不拼接用户自建的单边配对。"""
        halves = (('normal_dedicated', 'normal'), ('deepnight_whitelist_dedicated', 'deepnight'))
        for section, mode in halves:
            records = data[section]
            key = 'build_W5_' + mode
            old = records.get(key, {})
            if (old.get('id') != key or old.get('name') != '追踪者｜肉追'
                    or not old.get('is_active', True) or 'build_W5_fist_' + mode in records
                    or any(p.get('name') == '追踪者｜拳套减伤' for p in records.values())):
                return
        for section, mode in halves:
            merged = {}
            for key, record in data[section].items():
                merged[key] = record
                if key == 'build_W5_' + mode:
                    new_key = 'build_W5_fist_' + mode
                    merged[new_key] = factory[section][new_key]
            data[section] = merged

    @classmethod
    def _upgrade_loadout(cls, data, path):
        """只移除完整且未经编辑的旧内置配对。保留自建、单边修改及已设条件的流派。"""
        version = data.get('default_catalog_version', 0)
        if version >= _LOADOUT_CATALOG_VERSION:
            return
        current = cls._bundled_defaults('loadout')
        if version < 5:
            cls._split_raider(data, current)
        cls._add_wylder_fist(data, current)
        data.update(_preset_scope='loadout', default_catalog_version=_LOADOUT_CATALOG_VERSION)
        if version >= 4:
            return  # v4 已完成目录精简，不对个人补回的流派再次裁剪。
        normal = data['normal_dedicated']
        deep = data['deepnight_whitelist_dedicated']
        kept = current['normal_dedicated']
        if not normal.keys() & kept.keys():
            return
        referenced = set()
        for filename in ('optimizer_rules.json', 'optimizer_goals.json'):
            try:
                rules = json.loads(Path(path).with_name(filename).read_text(encoding='utf-8-sig'))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                return  # 无法确认旧条件或场景的引用时不裁剪。
            if not isinstance(rules, dict):
                return
            for key, value in rules.items():
                if filename == 'optimizer_rules.json' and value == []:
                    continue  # 手动清空条件后会留下空列表，不是仍在使用的条件。
                referenced.update(key.split('|')[1:])
        original = cls._legacy_reference()
        for nid, preset in original['normal_dedicated'].items():
            did = nid.removesuffix('_normal') + '_deepnight'
            if nid in kept or did in current['deepnight_whitelist_dedicated']:
                continue
            if nid in referenced or did in referenced:
                continue
            if (normal.get(nid) == preset and did in deep and
                    deep[did] == original['deepnight_whitelist_dedicated'].get(did)):
                del normal[nid], deep[did]

    @staticmethod
    def _is_screening(data):
        return data.get('version') == '1.0' or data.get('_screening_only') is True

    def __init__(self, data_dir: str = "data", scope: Optional[str] = None):
        if scope not in (None, "shop", "repo", "loadout"):
            raise ValueError("预设用途必须是商店筛选、仓库清理或配装优化")
        self.screening_only = False
        self.scope = scope
        self.data_dir = data_dir
        filename = f"presets_{scope}.json" if scope else "presets.json"
        self.presets_file = get_user_data_path(os.path.join(data_dir, filename))
        if scope == 'loadout' and Path(self.presets_file) != Path(get_user_data_path(data_dir)) / filename:
            raise ValueError('配装库指向了其他文件，已停止写入。请检查 presets_loadout.json')
        if scope in ("shop", "repo") and not os.path.exists(self.presets_file):
            legacy = os.path.join(os.path.dirname(self.presets_file), "presets.json")
            data = self._screening_default(self.presets_file)
            if data is None and os.path.exists(legacy):
                data = self._read_document(legacy)
                if data.get('_preset_scope') is not None:
                    raise ValueError("共享预设的用途标记不正确")
                if self._is_old_factory(data):
                    data = None
            if data is not None:
                # 原文件不变；并发启动时也不能覆盖已创建的独立预设。
                self._write_document(self.presets_file, data, overwrite=False)

        # 预设存储结构
        self.normal_general = None
        self.deepnight_general = None
        self.normal_dedicated = {}
        self.deepnight_whitelist_dedicated = {}
        self.deepnight_blacklist = None
        self.default_catalog_version = 0

        # 词条库缓存
        self._vocab_cache = {}

        # 加载预设
        self._loaded = False
        self.load_presets()

    def load_presets(self):
        """完整验证后再更新内存。既有个人规则不隐式混入新启用的内置方案。"""
        if not os.path.exists(self.presets_file):
            if self._loaded:
                raise ValueError("预设文件已丢失，未重置已有规则")
            self._initialize_default_presets()
            self.save_presets()
            self._loaded = True
            return
        data = self._read_document(self.presets_file)
        if self.scope == 'loadout' and self._is_screening(data):
            raise ValueError('配装库不能使用旧筛选预设')
        if data.get('_preset_scope') not in (None, self.scope):
            raise ValueError("预设用途与当前文件不符，请通过设置页导入")
        if (not self._loaded and self.scope in ('shop', 'repo') and self._is_old_factory(data)):
            # 已拆分但仍逐项等于旧出厂值。先验证新规则，再保留原有配装条件引用的配对。
            replacement = self._screening_default(self.presets_file) or self._bundled_defaults(self.scope)
            target = Path(self.presets_file).with_name('presets_loadout.json')
            if self.scope == 'repo' and not target.exists():
                self._upgrade_loadout(data, target)
                self._write_document(target, data, overwrite=False)
            self._write_document(self.presets_file, replacement)
            data = replacement
        if self.scope == 'loadout' and data.get('default_catalog_version', 0) < _LOADOUT_CATALOG_VERSION:
            self._upgrade_loadout(data, self.presets_file)
            self._write_document(self.presets_file, data)
        if (self.scope is None and not self._is_screening(data)
                and data['version'] == '2.0' and data.get('default_catalog_version', 0) < 3):
            staged = copy(self)
            staged._apply_document(data)
            staged._merge_bundled_defaults()
            staged.save_presets()
            self.__dict__.update(vars(staged))
        else:
            self._apply_document(data)

    def _apply_document(self, data):
        self.screening_only = self._is_screening(data)
        self.normal_general = data['normal_general']
        self.deepnight_general = data['deepnight_general']
        self.normal_dedicated = data['normal_dedicated']
        self.deepnight_whitelist_dedicated = data['deepnight_whitelist_dedicated']
        self.deepnight_blacklist = data['deepnight_blacklist']
        self.default_catalog_version = data.get('default_catalog_version', 0 if data['version'] == '2.0' else 3)
        self._loaded = True

    def save_presets(self):
        """保存预设到文件"""
        data = {
            "version": "2.0",
            "default_catalog_version": self.default_catalog_version,
            "normal_general": self.normal_general,
            "deepnight_general": self.deepnight_general,
            "normal_dedicated": self.normal_dedicated,
            "deepnight_whitelist_dedicated": self.deepnight_whitelist_dedicated,
            "deepnight_blacklist": self.deepnight_blacklist
        }
        if self.scope:
            data['_preset_scope'] = self.scope
        if self.screening_only:
            data['_screening_only'] = True
        self._write_document(self.presets_file, data)

    @staticmethod
    def _write_document(path, data, *, overwrite=True):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')
        if len(data) > _MAX_PRESET_BYTES:
            raise ValueError("预设文件超过安全大小上限")
        write_atomic(path, data, overwrite=overwrite)

    @staticmethod
    def _read_document(path, *, migration=False):
        with open(path, 'rb') as handle:
            raw = handle.read(_MAX_PRESET_BYTES + 1)
        if len(raw) > _MAX_PRESET_BYTES:
            raise ValueError("预设文件超过安全大小上限")
        try:
            data = json.loads(raw.decode('utf-8-sig'))
            if migration and isinstance(data, dict):
                data = data.get('v3')
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"预设文件格式错误：{exc}") from exc
        fields = ('version', 'normal_general', 'deepnight_general', 'normal_dedicated',
                  'deepnight_whitelist_dedicated', 'deepnight_blacklist')
        if not isinstance(data, dict) or any(field not in data for field in fields):
            raise ValueError("预设配置缺少必要字段")
        for key in ('normal_dedicated', 'deepnight_whitelist_dedicated'):
            if not isinstance(data[key], dict):
                raise ValueError("专用预设必须是对象")
            if any(not isinstance(record, dict) for record in data[key].values()):
                raise ValueError("专用预设条目必须是对象")
        records = [data[key] for key in ('normal_general', 'deepnight_general', 'deepnight_blacklist')]
        records.extend(data['normal_dedicated'].values())
        records.extend(data['deepnight_whitelist_dedicated'].values())
        for record in records:
            if record is None:
                continue
            if not isinstance(record, dict):
                raise ValueError("预设条目必须是对象")
            if 'affixes' not in record:
                raise ValueError("预设条目缺少词条列表")
            for key in ('affixes', 'required_affixes', 'blacklist_exceptions', 'excluded_affixes'):
                if key in record and (not isinstance(record[key], list) or
                                      not all(isinstance(item, str) for item in record[key])):
                    raise ValueError(f"预设 {key} 必须是词条列表")
            for key in ('affix_tiers', 'negative_tiers'):
                if key in record:
                    PresetManager._checked_negative_tiers(record[key])
            if 'official_scores' in record:
                PresetManager._checked_official_scores(record['official_scores'])
            if 'required_affix_groups' in record:
                PresetManager._validate_required_groups(record['required_affix_groups'])
            if 'is_active' in record and type(record['is_active']) is not bool:
                raise ValueError("预设启用状态必须是布尔值")
        if type(data.get('default_catalog_version', 0)) is not int:
            raise ValueError("预设目录版本无效")
        if 'scoring' in data and not isinstance(data['scoring'], dict):
            raise ValueError("评分配置无效")
        if data.get('_preset_scope') not in (None, 'shop', 'repo', 'loadout'):
            raise ValueError("预设用途标记无效")
        return data

    def export_presets(self, path: str, *, scoring=None):
        """仅导出当前用途；禁止把另一侧或旧共享预设当导出目标覆盖。"""
        directory = os.path.dirname(self.presets_file)
        destination = os.path.normcase(os.path.realpath(path))
        if Path(path).suffix.lower() != '.json' or Path(destination).suffix.lower() != '.json':
            raise ValueError("预设只能导出为 JSON 文件，请勿选择存档或数据库")
        if Path(destination).is_relative_to(Path(get_resource_path('data/relic_optimizer')).resolve()):
            raise ValueError("不能覆盖内置配装模板")
        for filename in ('presets.json', 'presets_shop.json', 'presets_repo.json', 'presets_loadout.json',
                         'screening_defaults/presets_shop.json', 'screening_defaults/presets_repo.json',
                         'settings.json', 'optimizer_presets.json', 'optimizer_rules.json', 'shop_qualified_relics.json',
                         'affix_catalog.json', 'build_requirements.json', 'default_presets.json',
                         'default_screening_presets.json', get_resource_path(_LOADOUT_DEFAULTS),
                         'default_shop_presets.json', 'preset_migration_v3.json',
                         get_resource_path(_SCREENING_DEFAULTS), get_resource_path(_SHOP_DEFAULTS),
                         get_resource_path(_MIGRATION_V3),
                         'official_relics.json', 'vessels.json'):
            live = os.path.join(directory, filename)
            for protected in (live, live + '.backup'):
                if destination == os.path.normcase(os.path.realpath(protected)):
                    raise ValueError("不能覆盖正在使用的预设或其备份，请选择其他导出位置")
                if os.path.exists(path) and os.path.exists(protected) and os.path.samefile(path, protected):
                    raise ValueError("导出目标指向正在使用的预设")
        data = self._read_document(self.presets_file)
        if getattr(self, 'scope', None):
            data['_preset_scope'] = self.scope
        if scoring is not None:
            data['scoring'] = scoring
        self._write_document(path, data)

    def import_presets(self, path: str, *, allow_cross_scope: bool = False):
        """验证后原子替换选定用途，另一侧及旧共享文件保持不变。"""
        data = self._read_document(path)
        source_scope = data.get('_preset_scope')
        if self.scope == 'loadout':
            if source_scope in ('shop', 'repo') or self._is_screening(data):
                raise ValueError('不能将筛选预设导入配装库')
        elif source_scope == 'loadout':
            raise ValueError('不能将配装库导入自动筛选')
        if source_scope and source_scope != getattr(self, 'scope', None) and not allow_cross_scope:
            raise ValueError("导入文件来自另一用途，须明确确认目标后才能复制")
        scoring = data.pop('scoring', None)
        if self.scope:
            data['_preset_scope'] = self.scope
        else:
            data.pop('_preset_scope', None)
        # 只升级可识别的旧 R07 配对，导入时不精简或补回其余流派。
        if self.scope == 'loadout' and data.get('default_catalog_version', 0) < 5:
            self._split_raider(data, self._bundled_defaults('loadout'))
        version = _LOADOUT_CATALOG_VERSION if self.scope == 'loadout' else _SCREENING_CATALOG_VERSION
        data['default_catalog_version'] = max(version, data.get('default_catalog_version', 0))
        target = Path(self.presets_file)
        if target.exists():
            if (self.scope in (None, 'repo') and self._is_screening(data)
                    and not self.screening_only):
                # 导入旧规则前先保留原配装库，包括用户修改过的流派。
                grade_file = target.with_name('presets_loadout.json')
                if not grade_file.exists():
                    current = self._read_document(target)
                    current.update(_preset_scope='loadout')
                    self._write_document(grade_file, current, overwrite=False)
            self._write_document(self.presets_file + '.backup', target.read_bytes())
        self._write_document(self.presets_file, data)
        self._apply_document(data)
        return scoring

    def _initialize_default_presets(self):
        # 文件缺失或损坏时中止，不得将空白筛选规则写成默认值。
        self._apply_document(self._bundled_defaults(self.scope))

    @property
    def default_label(self):
        pinned = self.scope in ('shop', 'repo') and (Path(self.presets_file).parent / 'screening_defaults').exists()
        if self.scope is None:
            return '内置仓库规则（商店同步，如需分别恢复请先在设置中拆分）'
        return '本地初始筛选预设' if pinned else '程序内置版本'

    def restore_bundled_defaults(self):
        """仅重置当前用途；旧版筛选优先恢复本地初始规则。"""
        payload = self._screening_default(self.presets_file) or self._bundled_defaults(self.scope)
        self._write_document(self.presets_file, payload)
        self._apply_document(payload)
        self._vocab_cache.clear()

    def _merge_bundled_defaults(self):
        """老共享分级库仅补已有流派的分支和分级，不再把整套目录加入用户库。"""
        bundled = self._bundled_defaults('loadout')
        self.normal_general = self.normal_general or bundled['normal_general']
        self.deepnight_general = self.deepnight_general or bundled['deepnight_general']
        self.deepnight_blacklist = self.deepnight_blacklist or bundled['deepnight_blacklist']
        for mode, field in (('normal', 'normal_dedicated'),
                            ('deepnight', 'deepnight_whitelist_dedicated')):
            current = getattr(self, field)
            replaced = set()
            for pid, preset in bundled[field].items():
                if pid not in current:
                    base, _, variant = pid.removeprefix('build_').removesuffix('_' + mode).partition('_')
                    parent = f'build_{base}_{mode}'
                    if (not variant or base == 'R07' or (base, variant) == ('W5', 'fist')
                            or parent not in current):
                        continue
                    current[pid] = dict(preset, is_active=current[parent].get('is_active', True))
                    replaced.add(parent)
                elif mode == 'normal':
                    if 'official_scores' not in current[pid]:
                        current[pid]['official_scores'] = preset.get('official_scores', {}).copy()
                    for affix in ('出击时，武器战技改为落雷',
                                  '【追踪者】发动技艺时，轻攻击能使出缠绕火焰的追加攻击（仅限大剑）'):
                        if affix in preset.get('affixes', []) and affix not in current[pid].get('affixes', []):
                            current[pid].setdefault('affixes', []).append(affix)
                            current[pid].setdefault('affix_tiers', {})[affix] = preset['affix_tiers'][affix]
                if pid in {f'build_{build_id}_{mode}' for build_id in ('R01', 'R02', 'R07')}:
                    affix = '血量偏低时，能提升减伤率'
                    if affix not in current[pid].get('affixes', []):
                        current[pid].setdefault('affixes', []).append(affix)
                        current[pid].setdefault('affix_tiers', {})[affix] = 'secondary'
            for parent in replaced:
                current[parent]['is_active'] = False
        self.default_catalog_version = 3

    def load_vocabulary(self, preset_type: str, for_editing: bool = True) -> List[str]:
        """
        加载词条库

        Args:
            preset_type: 预设类型
            for_editing: 是否用于编辑（True=仅加载常规词条，False=加载完整词条库）

        Returns:
            词条列表（已清洗）
        """
        # 生成缓存键（区分编辑和识别）
        cache_key = f"{preset_type}_{'edit' if for_editing else 'full'}"

        # 检查缓存
        if cache_key in self._vocab_cache:
            return self._vocab_cache[cache_key]

        # 确定词条库文件
        if preset_type == PRESET_TYPE_NORMAL_WHITELIST:
            # 编辑模式：只加载normal.txt
            # 识别模式：加载normal.txt + normal_special.txt
            files = ["normal.txt"] if for_editing else ["normal.txt", "normal_special.txt"]
        elif preset_type == PRESET_TYPE_DEEPNIGHT_WHITELIST:
            files = ["deepnight_pos.txt"]
        elif preset_type == PRESET_TYPE_DEEPNIGHT_BLACKLIST:
            files = ["deepnight_neg.txt"]
        else:
            return []

        vocabulary = []
        for filename in files:
            # 词条库是静态资源，只读
            filepath = get_resource_path(os.path.join(self.data_dir, filename))
            if not os.path.exists(filepath):
                log_debug(f"[警告] 词条库文件不存在: {filepath}")
                continue

            with open(filepath, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue

                    # 支持两种格式：行号→词条 或 直接词条
                    if '→' in line:
                        entry = line.split('→', 1)[1].strip()
                    else:
                        entry = line

                    # 不清洗词条，保留原始格式（包括【】等特殊符号）
                    if entry:
                        vocabulary.append(entry)

        # 缓存
        self._vocab_cache[cache_key] = vocabulary
        return vocabulary

    # ==================== 通用预设操作 ====================

    def get_general_preset(self, mode: str) -> Optional[Dict]:
        """获取通用预设"""
        if mode == "normal":
            return self.normal_general
        elif mode == "deepnight":
            return self.deepnight_general
        return None

    def _preset_tiers(self, affixes, tiers, inherited=()):
        if self.screening_only and not tiers:
            return None  # 不能给旧版勾选的词条凭空添加“次要”评分。
        return self._checked_tiers(affixes, tiers, inherited)

    @staticmethod
    def _checked_tiers(affixes, tiers, inherited=()):
        if tiers is None:
            return None
        allowed = set(affixes) | set(inherited)
        if not isinstance(tiers, dict) or any(
                name not in allowed or tier not in POSITIVE_TIERS + NEGATIVE_TIERS
                for name, tier in tiers.items()):
            raise ValueError("词条等级配置无效")
        return {**{name: tiers.get(name, "secondary") for name in affixes},
                **{name: tier for name, tier in tiers.items() if name in inherited}}

    @staticmethod
    def _checked_negative_tiers(tiers):
        if tiers is None:
            return None
        if not isinstance(tiers, dict) or any(
                not isinstance(name, str) or tier not in POSITIVE_TIERS + NEGATIVE_TIERS
                for name, tier in tiers.items()):
            raise ValueError("负面词条等级配置无效")
        return tiers.copy()

    def update_general_preset(self, mode: str, affixes: List[str], affix_tiers=None,
                              negative_tiers=None, official_scores=None):
        """更新通用预设的词条"""
        grades = self._preset_tiers(affixes, affix_tiers)
        if mode == "normal":
            preset = self.normal_general
        elif mode == "deepnight":
            preset = self.deepnight_general
        else:
            raise ValueError("未知遗物模式")
        preset = dict(preset, affixes=list(affixes))
        preset["affix_tiers"] = (grades if grades is not None else
                                 {a: t for a, t in preset.get("affix_tiers", {}).items() if a in affixes})
        if mode == "deepnight" and negative_tiers is not None:
            preset["negative_tiers"] = self._checked_negative_tiers(negative_tiers)
        if mode == 'normal' and official_scores is not None:
            preset['official_scores'] = self._checked_official_scores(official_scores)
        _commit(self, **{mode + '_general': preset})

    # ==================== 专用预设操作 ====================

    def get_dedicated_presets(self, mode: str) -> Dict[str, Dict]:
        """获取专用预设列表"""
        if mode == "normal":
            return self.normal_dedicated
        elif mode == "deepnight":
            return self.deepnight_whitelist_dedicated
        return {}

    def get_active_dedicated_presets(self, mode: str) -> List[Dict]:
        """获取激活的专用预设列表"""
        presets = self.get_dedicated_presets(mode)
        return [p for p in presets.values() if p.get("is_active", True)]

    def checked_loadout_name(self, hero, title):
        """角色前缀用于界面过滤，名称在同一角色的两个模式中都不能冲突。"""
        from core.loadout_optimizer import HEROES
        if self.scope != 'loadout' or self.screening_only:
            raise ValueError('请在配装优化中创建流派')
        if hero not in HEROES:
            raise ValueError('请选择流派所属角色')
        title = title.strip()
        if not title or len(title) > 48 or not title.isprintable() or '｜' in title or '|' in title:
            raise ValueError('请输入 1–48 个字符的流派名称，不含竖线或换行')
        name = f'{hero}｜{title}'
        for mode in ('normal', 'deepnight'):
            if any(p.get('name', '').strip().casefold() == name.casefold()
                   for p in self.get_dedicated_presets(mode).values()):
                raise ValueError('该角色已有同名流派，请换一个名称')
        return name

    def create_loadout_pair(self, hero, title, *, normal_source=None, deepnight_source=None):
        """用独立 ID 一次保存两份评分，不复制筛选规则或原组合的必备条件。"""
        name = self.checked_loadout_name(hero, title)
        base = f'build_custom_{uuid.uuid4().hex}'
        normal_id, deep_id = base + '_normal', base + '_deepnight'

        def make(mode, pid, source_id):
            presets = self.get_dedicated_presets(mode)
            source = {}
            if source_id not in (None, 'general', 'none'):
                source = presets.get(source_id)
                if not source or not source.get('is_active', True):
                    raise ValueError('要复制的流派已不可用，请重新选择')
            return self._make_dedicated_preset(
                mode, pid, name, source.get('affixes', []), affix_tiers=source.get('affix_tiers'),
                excluded_affixes=source.get('excluded_affixes'), negative_tiers=source.get('negative_tiers'),
                official_scores=source.get('official_scores'))

        normal = make('normal', normal_id, normal_source)
        deep = make('deepnight', deep_id, deepnight_source)
        _commit(self, normal_dedicated={**self.normal_dedicated, normal_id: normal},
                deepnight_whitelist_dedicated={**self.deepnight_whitelist_dedicated, deep_id: deep})
        return normal_id, deep_id

    def is_custom_loadout_pair(self, normal_id, deep_id):
        if self.scope != 'loadout' or normal_id not in self.normal_dedicated:
            return False
        if not re.fullmatch(r'build_custom_[0-9a-f]{32}_normal', normal_id):
            return False
        if deep_id != normal_id.removesuffix('_normal') + '_deepnight':
            return False
        normal = self.normal_dedicated[normal_id]
        deep = self.deepnight_whitelist_dedicated.get(deep_id, {})
        return (normal.get('id') == normal_id and deep.get('id') == deep_id
                and normal.get('name') == deep.get('name'))

    def delete_loadout_pair(self, normal_id, deep_id):
        """仅对选中的同一自建配对生效，不触及混搭、内置或旧版独立记录。"""
        if not self.is_custom_loadout_pair(normal_id, deep_id):
            raise ValueError('请在普通和深夜栏选择同一自建流派')
        normal = self.normal_dedicated.copy()
        deep = self.deepnight_whitelist_dedicated.copy()
        del normal[normal_id], deep[deep_id]
        _commit(self, normal_dedicated=normal, deepnight_whitelist_dedicated=deep)

    def create_dedicated_preset(self, mode: str, name: str, affixes: List[str],
                                required_affixes=None, blacklist_exceptions=None,
                                required_affix_groups=None, affix_tiers=None,
                                negative_tiers=None, excluded_affixes=None,
                                official_scores=None) -> str:
        """创建单项筛选预设，返回预设 ID。"""
        preset_id = str(uuid.uuid4())
        preset = self._make_dedicated_preset(
            mode, preset_id, name, affixes, required_affixes, blacklist_exceptions,
            required_affix_groups, affix_tiers, negative_tiers, excluded_affixes, official_scores)
        commit_dedicated(self, mode, {**self.get_dedicated_presets(mode), preset_id: preset})
        return preset_id

    def _make_dedicated_preset(self, mode, preset_id, name, affixes, required_affixes=None,
                               blacklist_exceptions=None, required_affix_groups=None, affix_tiers=None,
                               negative_tiers=None, excluded_affixes=None, official_scores=None):
        presets = self.get_dedicated_presets(mode)
        if preset_id in presets:
            raise ValueError('预设 ID 已存在，请重试')
        if len(presets) >= 500:
            raise ValueError("专用预设数量已达上限（500个）")

        grouped_supplied = required_affix_groups is not None
        if required_affix_groups is None:
            required_affixes = list(required_affixes or [])
            required_affix_groups = [[a] for a in required_affixes]
        else:
            required_affix_groups = self._validate_required_groups(required_affix_groups)
            required_affixes = [a for group in required_affix_groups for a in group]
        allowed_affixes = set(affixes) | self._active_general_affixes(mode)
        if not set(required_affixes) <= allowed_affixes - set(excluded_affixes or []):
            raise ValueError("必须词条必须属于有效词条")
        blacklist_exceptions = list(blacklist_exceptions or []) if mode == "deepnight" else []
        excluded = list(dict.fromkeys(excluded_affixes or []))
        if not set(excluded) <= self._active_general_affixes(mode) or set(excluded) & set(affixes):
            raise ValueError("排除词条必须来自通用预设，且不能同时作为专属词条")
        preset_type = PRESET_TYPE_NORMAL_WHITELIST if mode == "normal" else PRESET_TYPE_DEEPNIGHT_WHITELIST

        preset = {
            "id": preset_id,
            "name": name,
            "type": preset_type,
            "affixes": list(affixes),
            "affix_tiers": self._preset_tiers(affixes, affix_tiers,
                                               self._active_general_affixes(mode)) or
                           ({} if self.screening_only else {a: "secondary" for a in affixes}),
            "excluded_affixes": excluded,
            "required_affixes": required_affixes,
            "blacklist_exceptions": blacklist_exceptions,
            "is_general": False,
            "is_active": True
        }
        if grouped_supplied:
            preset["required_affix_groups"] = required_affix_groups
        if mode == "deepnight":
            preset["negative_tiers"] = self._checked_negative_tiers(negative_tiers) or {}

        if mode == "normal":
            preset["official_scores"] = self._checked_official_scores(official_scores)
        return preset

    def update_dedicated_preset(self, mode: str, preset_id: str, name: str = None, affixes: List[str] = None,
                                required_affixes=None, blacklist_exceptions=None,
                                required_affix_groups=None, affix_tiers=None,
                                negative_tiers=None, excluded_affixes=None,
                                official_scores=None):
        """更新专用预设"""
        presets = self.get_dedicated_presets(mode)

        if preset_id not in presets:
            raise ValueError(f"预设不存在: {preset_id}")

        # 先验证完整改动，失败时不修改正在使用的预设。
        preset = presets[preset_id].copy()
        useful = list(affixes) if affixes is not None else preset["affixes"]
        grouped_existing = "required_affix_groups" in preset
        if required_affix_groups is not None:
            groups = self._validate_required_groups(required_affix_groups)
            required = [a for group in groups for a in group]
        elif required_affixes is not None:
            required = list(required_affixes)
            groups = [[a] for a in required]
        elif grouped_existing:
            groups = self._validate_required_groups(preset.get("required_affix_groups"))
            required = [a for group in groups for a in group]
        else:
            required = list(preset.get("required_affixes", []))
            groups = [[a] for a in required]
        excluded = list(dict.fromkeys(excluded_affixes if excluded_affixes is not None
                                       else preset.get("excluded_affixes", [])))
        allowed_affixes = (set(useful) | self._active_general_affixes(mode)) - set(excluded)
        # 原共享库的逐件筛选条件不约束配装编辑；组合条件由 optimizer_rules.json 管理。
        scoring_only = self.scope == 'loadout' and required_affix_groups is None and required_affixes is None
        if not scoring_only and not set(required) <= allowed_affixes:
            raise ValueError("必须词条必须属于有效词条，且不能排除")
        if name is not None:
            preset["name"] = name
        preset["affixes"] = useful
        grades = self._preset_tiers(useful, affix_tiers, self._active_general_affixes(mode))
        preset["affix_tiers"] = (grades if grades is not None else
                                 {a: t for a, t in preset.get("affix_tiers", {}).items()
                                  if a in set(useful) | self._active_general_affixes(mode)})
        preset["required_affixes"] = required
        if required_affix_groups is not None or grouped_existing:
            preset["required_affix_groups"] = groups
        if blacklist_exceptions is not None:
            preset["blacklist_exceptions"] = list(blacklist_exceptions) if mode == "deepnight" else []
        if negative_tiers is not None and mode == "deepnight":
            preset["negative_tiers"] = self._checked_negative_tiers(negative_tiers)
        if mode == 'normal' and official_scores is not None:
            preset['official_scores'] = self._checked_official_scores(official_scores)
        if set(excluded) & set(useful) or (excluded_affixes is not None and
                                           not set(excluded) <= self._active_general_affixes(mode)):
            raise ValueError("排除词条必须来自通用预设，且不能同时作为专属词条")
        if excluded_affixes is not None:
            preset["excluded_affixes"] = excluded

        commit_dedicated(self, mode, {**presets, preset_id: preset})

    @staticmethod
    def _checked_official_scores(scores):
        if scores is None:
            return {}
        if not isinstance(scores, dict) or any(
                not str(key).isdigit() or isinstance(value, bool) or
                not isinstance(value, int) or not -999 <= value <= 999
                for key, value in scores.items()):
            raise ValueError('官方遗物分数无效')
        return {str(key): value for key, value in scores.items()}

    @staticmethod
    def _validate_required_groups(groups):
        if not isinstance(groups, list):
            raise ValueError("必须词条组格式无效")
        result = []
        for group in groups:
            if not isinstance(group, list) or not group:
                raise ValueError("必须词条组不能为空")
            if not all(isinstance(entry, str) and entry for entry in group):
                raise ValueError("必须词条组包含无效词条")
            result.append(list(dict.fromkeys(group)))
        return result

    def _active_general_affixes(self, mode: str) -> set:
        general = self.get_general_preset(mode)
        if not general or not general.get("is_active", True):
            return set()
        affixes = general.get("affixes", [])
        return set(affixes) if isinstance(affixes, list) else set()

    def delete_dedicated_preset(self, mode: str, preset_id: str):
        """删除专用预设"""
        presets = self.get_dedicated_presets(mode)

        if preset_id in presets:
            updated = presets.copy()
            del updated[preset_id]
            commit_dedicated(self, mode, updated)

    def toggle_preset_active(self, mode: str, preset_id: str):
        """切换预设激活状态"""
        presets = self.get_dedicated_presets(mode)

        if preset_id in presets:
            changed = dict(presets[preset_id], is_active=not presets[preset_id].get("is_active", True))
            commit_dedicated(self, mode, {**presets, preset_id: changed})

    def move_preset(self, mode: str, preset_id: str, direction: str):
        """
        移动预设位置

        Args:
            mode: 预设模式 ("normal" 或 "deepnight")
            preset_id: 预设ID
            direction: 移动方向 ("up" 或 "down")
        """
        presets = self.get_dedicated_presets(mode)
        preset_ids = list(presets.keys())

        if preset_id not in preset_ids:
            return

        current_index = preset_ids.index(preset_id)

        if direction == "up" and current_index > 0:
            # 交换位置
            preset_ids[current_index], preset_ids[current_index - 1] = preset_ids[current_index - 1], preset_ids[current_index]
        elif direction == "down" and current_index < len(preset_ids) - 1:
            # 交换位置
            preset_ids[current_index], preset_ids[current_index + 1] = preset_ids[current_index + 1], preset_ids[current_index]
        else:
            return

        commit_dedicated(self, mode, {pid: presets[pid] for pid in preset_ids})

    # ==================== 黑名单预设操作 ====================

    def get_blacklist_preset(self) -> Optional[Dict]:
        """获取黑名单预设"""
        return self.deepnight_blacklist

    def update_blacklist_preset(self, affixes: List[str]):
        """更新黑名单预设的词条"""
        _commit(self, deepnight_blacklist=dict(self.deepnight_blacklist, affixes=list(affixes)))