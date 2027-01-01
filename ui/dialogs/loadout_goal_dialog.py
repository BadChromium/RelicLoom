"""Editable loadout-only scenario, plus shared ordinary/deep explanations."""
import json

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QGridLayout, QLabel, QMessageBox, QScrollArea,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from core.loadout_goals import MODES, COMPONENTS, RANGES, CombatModel, normalize_goal
from core.loadout_survival import ELEMENTS, POLICIES, SOURCES, WINDOWS


def read_goals(path):
    if not path.exists():
        return {}
    result = json.loads(path.read_text(encoding='utf8'))
    if not isinstance(result, dict):
        raise ValueError('optimizer_goals.json 必须是按流派保存的场景设置')
    return result


def save_goal(path, key, settings):
    data = read_goals(path)
    data[key] = normalize_goal(settings)
    encoded = json.dumps(data, indent=2, ensure_ascii=False).encode('utf8')
    out = QSaveFile(str(path))
    if (not out.open(QIODevice.WriteOnly) or out.write(encoded) != len(encoded)
            or not out.commit()):
        raise OSError(out.errorString())


def route_label(cfg):
    route = f"监牢 {cfg['gaols']} · 罪人 {cfg['invaders']}"
    if cfg['alt_weight']:
        route += f" / {cfg['alt_gaols']}、{cfg['alt_invaders']}（{cfg['alt_weight']}%）"
    return route


def headline(page):
    if page.get('peak_damage') is None:
        return (f"最优 {page['score']} 分｜备选须达到 {page['min_score']} 分"
                f"（最优分的 {round(page['min_ratio']*100)}%）")
    lead = '仅列峰值组合' if page['objective'] == 'peak' else f"入围 ≥ {page['damage_floor']:.4f}×"
    return f"峰值 {page['peak_damage']:.4f}×｜{lead}｜入围最高 {page['score']} 分"


def risk_lines(r):
    on, off = r['on'], r['off']
    trigger = '、'.join(r['triggered']) or '无遗物易伤生效'
    return [f"当前 HP {r['current']:.1f} / {r['hp']:.1f}　指定来伤稳定等效血量 {r['stable_mix']:.1f}",
            '稳定等效血量（不含免伤与临时窗口）　' + ' · '.join(f'{k} {v:.1f}' for k, v in r['stable'].items()),
            f"红安定：{'已装备' if r['red'] else '未装备'}　易伤 {r['curses']} 条　{trigger}"
            + ('　另有持续触发来源' if r['outside'] else '') + (f"　联动 +{r['bonus']} 分" if r['bonus'] else ''),
            f"窗口外：未免 {off['raw']:.1f} · 免伤率 {off['p']:.0%} · 期望承伤 {off['mean']:.1f} · 倒地 {off['ko']:.1%}",
            f"关键一击：未免 {on['raw']:.1f} · 免伤率 {on['p']:.0%} · 期望承伤 {on['mean']:.1f} · 倒地 {on['ko']:.1%}",
            f"关键一击相对窗口外：期望承伤 {on['mean'] - off['mean']:+.1f} · 倒地率 {(on['ko'] - off['ko']) * 100:+.1f} 个百分点",
            f"按受击占比加权：平均承伤 {r['mean']:.1f} · 倒地 {r['ko']:.1%}"]


def factors_text(factors):
    return '  ×  '.join(f'{name} {rate:.5g}' for name, rate in factors) or '无已计入的乘区（1×）'


class GoalDialog(QDialog):
    def __init__(self, metrics, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle('场景与生存 · 仅用于配装优化')
        self.resize(790, 624)
        self.fields = {}
        self.metrics = metrics
        default = CombatModel(metrics)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(18, 15, 18, 15)
        self.root.setSpacing(12)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setStyleSheet('font-weight:bold; font-size:11pt;')
        self.root.addWidget(self.preview)
        self.tabs = QTabWidget()
        self.root.addWidget(self.tabs, 1)
        self._tab('输出与路线')
        self._choice('mode', '搜索目标', MODES, 0)
        self._num('ratio', '均衡 · 保留峰值', 0, 1, '%')
        self._choice('scene', '攻击场景', {'': '自动 · ' + default.scene,
                                      **{n: n for n, _ in default.scenes}}, 1, span=3)
        self._choice('component', '计算伤害分量', COMPONENTS, 2)
        self._choice('three_weapon', '三把武器条件', {'': '未达成', **{
            n: n.split('类别为')[1].split('的武器')[0] for n in default.weapons}}, 2, 1)
        self._num('gaols', '路线 A · 监牢', 3)
        self._num('invaders', '罪人', 3, 1)
        self._num('alt_gaols', '路线 B · 监牢', 4)
        self._num('alt_invaders', '罪人', 4, 1)
        self._num('alt_weight', '路线 B 概率', 5, 0, '%')
        self._check('temporary', '已触发涂脂、受击等临时增伤', 5, 1)
        self._check('beast_claw', '开局必须生效：兽爪', 6)
        self._check('family', '复仇者：弗雷德利克在场', 6, 1)
        self._check('full_hp', '不触发「血量没有全满时，降低攻击力」', 7, wide=True)
        self._note('勾选条件仍需装备对应词条。每个监牢 ×1.05，每个罪人 ×1.07，同词条只开启一次。'
                   'B 为 0% 时只算 A，否则按同一套装两条路线的伤害加权。倍率只比较选定分量，'
                   '不等同于实际跳字；未确认、额外固定伤害和队友增益不折算。', 8)
        self._tab('红安定与易伤')
        self._choice('curse_policy', '易伤限制', POLICIES, 0, span=3)
        self._choice('window', '关键一击时', WINDOWS, 1, span=3)
        self._choice('external', '持续触发来源', {k: v[0] for k, v in SOURCES.items()}, 2, span=3)
        self._num('layers', '连续闪避层数', 3)
        self._num('exposure', '窗口内受击占比', 3, 1, '%')
        self._num('proc_rate', '红安定免伤概率', 4, 0, '%')
        self._num('residual', '成功仍受伤害', 4, 1, ' 点')
        self._num('synergy', '联动额外偏好分', 5, 0, ' 分')
        self._note('只数闪避后、连续闪避、喝瓶三类遗物负面，同名两份也算两条。闪避后和喝瓶承伤 ×1.45，'
                   '连闪按每层 ×1.35。蓝安定不提供免伤。红安定只在降低减伤率时判定一次，'
                   '不会按来源数量重复免伤。默认 20% 和残余 1 点是估计值，不代表免疫异常。', 6)
        self._note('联动分默认 0。仅在有红安定、唯一易伤于所选窗口生效、有受击机会且没有其他持续触发来源时加一次。'
                   '例如 E 为 −12，联动 +16 后净得 +4；不改写原等级。不限份数时不可加分。', 7)
        self._tab('受击与安全线')
        self._num('base_hp', '遗物前基础 HP', 0)
        self._num('current_hp', '受击前血量比例', 0, 1, '%')
        self._num('hit', '遗物前来伤', 1, 0, ' 点')
        self._choice('incoming', '来伤类型', ELEMENTS, 1, 1)
        self._num('physical_share', '混合来伤物理占比', 2, 0, '%')
        self._num('churches', '大教堂击破数', 2, 1)
        self._num('ko_max', '关键一击倒地率 ≤', 3, 0, '%')
        self._num('stable_min', '稳定等效血量 ≥', 3, 1, ' 点')
        self._check('max_stats', '计入 12 级起的职业生命力调整', 4)
        self._check('revived', '复活后的血量惩罚已触发', 4, 1)
        self._check('knocked', '已在被弹飞后的减伤窗口', 5)
        self._note('安全线先于伤害和分数生效。100% / 0 点表示不限制。当前 HP 按配装后血量上限换算，'
                   '伤害恰好等于当前 HP 也倒地。稳定等效血量按满血和指定来伤比例计算，不含红安定、蓝泪、弹飞及三种易伤窗口。', 6)
        self._note('纯物理直接选物理。混伤请选择对应属性，另填物理占比。单次命中先分别减伤再相加。'
                   '受击前血量低于 40% 才计入所带蓝泪。这里是独立的防守场景，不会改变输出页的降攻开关。', 7)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        buttons.button(QDialogButtonBox.Save).setText('保存到该流派组合')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.button(QDialogButtonBox.RestoreDefaults).setText('恢复默认')
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(lambda: self._fill(default.cfg))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.root.addWidget(buttons)
        self._fill(settings)
        for w in self.fields.values():
            signal = (w.valueChanged if isinstance(w, QSpinBox) else w.toggled
                      if isinstance(w, QCheckBox) else w.currentIndexChanged)
            signal.connect(self._sync)

    def _tab(self, title):
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        panel = QWidget()
        scroll.setWidget(panel)
        self.tabs.addTab(scroll, title)
        self.grid = QGridLayout(panel)
        self.grid.setAlignment(Qt.AlignTop)
        self.grid.setContentsMargins(16, 18, 16, 14)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(12)
        for col in (1, 3):
            self.grid.setColumnStretch(col, 1)

    def _put(self, key, label, w, row, col, span):
        self.fields[key] = w
        w.setMinimumHeight(29)
        self.grid.addWidget(QLabel(label), row, col * 2)
        self.grid.addWidget(w, row, col * 2 + 1, 1, span)

    def _num(self, key, label, row, col=0, suffix=''):
        w = QSpinBox()
        w.setRange(*RANGES[key])
        w.setSuffix(suffix)
        self._put(key, label, w, row, col, 1)

    def _choice(self, key, label, choices, row, col=0, span=1):
        w = QComboBox()
        for k in choices:
            w.addItem(choices[k] if isinstance(choices, dict) else k, k)
        w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        w.setMinimumContentsLength(5)
        self._put(key, label, w, row, col, span)

    def _check(self, key, label, row, col=0, wide=False):
        self.fields[key] = w = QCheckBox(label)
        self.grid.addWidget(w, row, col * 2, 1, 4 if wide else 2)

    def _note(self, text, row):
        note = QLabel(text)
        note.setWordWrap(True)
        note.setStyleSheet('padding:7px; border-left:3px solid palette(highlight);')
        self.grid.addWidget(note, row, 0, 1, 4)

    def _fill(self, settings):
        for k, w in self.fields.items():
            value = settings[k]
            if isinstance(w, QComboBox):
                w.setCurrentIndex(max(0, w.findData(value)))
            elif isinstance(w, QSpinBox):
                w.setValue(value)
            else:
                w.setChecked(value)
        self._sync()

    def _sync(self):
        w = self.fields
        for key in ('family', 'beast_claw'):
            w[key].setEnabled(self.metrics.hero == '复仇者')
        w['physical_share'].setEnabled(w['incoming'].currentData() != '物理')
        w['ratio'].setEnabled(w['mode'].currentData() == 'balanced')
        w['three_weapon'].setEnabled(w['three_weapon'].count() > 1)
        free = w['curse_policy'].currentData() == 'free'
        w['synergy'].setEnabled(not free)
        if free:
            w['synergy'].setValue(0)
        self.preview.setText({'score': '综合配装 · 按偏好分排名，倍率仅供对比',
                              'peak': '极限输出 · 仅列出达到峰值的组合，按综合分排名',
                              'balanced': f"均衡配装 · 先求峰值，再按综合分排列达到 {w['ratio'].value()}% 的组合"}
                             [w['mode'].currentData()])

    def values(self):
        return normalize_goal({k: w.currentData() if isinstance(w, QComboBox) else
                               w.value() if isinstance(w, QSpinBox) else w.isChecked()
                               for k, w in self.fields.items()})

    def accept(self):
        try:
            CombatModel(self.metrics, self.values())
        except ValueError as exc:
            QMessageBox.warning(self, '检查场景设置', str(exc))
            return
        super().accept()
