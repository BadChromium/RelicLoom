"""追踪者拳套减伤：先匹配六槽钩爪档位，再比较收招后的一击与等强两击。"""
from time import monotonic

from core import loadout_survival as life, raider_cycle as cycle, raider_optimizer as shared
from core.loadout_goals import DOUBLE_HOOK, normalize_goal
from core.loadout_optimizer import VAMP

STYLE = 'W5_fist'
STARTER = "Wylder's Urn"
BLEED = '【追踪者】技艺会附加引发异常状态出血的效果'
# Low two bits encode the requested priority. Duplicate hooks never sum into another tier.
_TIERS = ('free', 'bleed', 'more', 'both')
HOOK_MODES = {'auto': '自动', 'both': '双钩+出血', 'more': '双钩', 'bleed': '钩爪出血', 'free': '纯减伤'}
HOOK_HINT = '自动：双钩+出血 → 双钩 → 钩爪出血 → 纯减伤。指定词条时必须满足；纯减伤不强制钩爪词条。'
_RALLY, _RISK = 4, 8
_VIGOR = {name: 20 * value for name, value in life.VIGOR.items() if name.startswith('【追踪者】')}
_NAMES = (*life.FLAT, *_VIGOR, life.HP, cycle.DEEP_HP, life.BLUE, life.KNOCK,
          life.CHURCH, life.REVIVED, *life.REDUCTION, *life.PERMANENT, *life.CURSES, life.RED)
_INDEX = {key: i for i, key in enumerate(_NAMES)}


def _hooks(names):
    return (2 if DOUBLE_HOOK in names else 0) | int(BLEED in names)


class _Inventory(shared._Inventory):
    index = _INDEX

    def __init__(self, items, rules, check, grades):
        self.grades = grades
        super().__init__(items, rules, check)

    def roles(self, item):
        names = item['affixes']
        return (_hooks(names) | (_RALLY if any(v in names for v in VAMP) else 0)
                | (_RISK if self.grades.risky(item) else 0))


def _defenses(rows):
    return cycle.base_defenses(dict(zip(_NAMES, rows.T, strict=True)), 1120., _VIGOR)


class _Pool(shared._PursuitPool):
    hero = '追踪者'
    names = _NAMES
    defenses = staticmethod(_defenses)

    def __init__(self, hook, cfg):
        super().__init__(cfg)
        self.hook = hook

    def priority(self, roles):
        mode = roles & 3
        risk = bool(roles & _RISK)
        required = mode if self.hook == 'auto' else _TIERS.index(self.hook)
        tier = (required, not risk) if mode & required == required else None
        return risk, tier


def _result(answer, cups, grades, hook, best, require_red, cfg, rules):
    (i, ratios), gear, score, output = answer
    cup, normal, deep = cups[i]
    active, annotated = shared._annotate(gear)
    names = {n for item in gear for n in item['affixes']}
    actual = _hooks(names)
    mode, clean = best
    red = any(cycle.is_red(item) for item in gear)
    safety = life.Survival(cfg, '追踪者')
    if (len({r['id'] for r in gear}) != 6 or active != shared.FIST or names.isdisjoint(VAMP)
            or actual & mode != mode or (hook == 'auto' and actual != mode)
            or (require_red and not red) or not rules.matches(map(rules.signature, gear))
            or not safety.permits(safety.evaluate(gear))
            or any(slot not in ('*', r['color']) for slot, r in zip(normal + deep, gear))):
        raise RuntimeError('库存实例与硬条件复核不一致，已停止推荐。')
    warnings = []
    if not clean:
        warnings.append('该档位需要含 E 级或未量化持续损耗、异常累积的遗物，请核对负面词条。')
    tokens = tuple(t for item in gear for t in cycle.tokens(item, _INDEX))
    info = _defenses(cycle.count_rows([tokens], _INDEX))
    label = ('自动 → ' if hook == 'auto' else '指定：') + HOOK_MODES[_TIERS[mode]]
    if actual != mode:
        label += '（实际含' + HOOK_MODES[_TIERS[actual]] + '）'
    return dict(status='ready' if clean else 'transition', warnings=warnings, fist=True,
                requested_hook=hook, resolved_hook=_TIERS[mode], actual_hook=_TIERS[actual],
                hook_label=label, ratios=ratios, pool=active, red=red, require_red=require_red,
                score=score, output=output, full=float(info['full'][0]), low=int(info['low'][0]),
                knock=bool(info['knock'][0]), downsides=shared._downsides(gear),
                rally=(1.25 if VAMP[1] in names else 1.) * (1.35 if VAMP[2] in names else 1.),
                vessel=cup['name_en'], vessel_name=cup.get('name', cup['name_en']),
                obtain=cup.get('obtain_en', ''), slot_colors=list(normal + deep), relics=annotated,
                manual_groups=len(rules.positive), exclusions=len(rules.exclude),
                policy=cfg['curse_policy'], stable_min=cfg['stable_min'], ko_max=cfg['ko_max'])


def recommend(relics, vessels, presets, scoring_config, *, hook='auto', require_red=False,
              required_groups=None, goal=None, cancelled=None, progress=None, time_limit=60):
    """Never relax an explicit hook, original hard requirement, or vessel limit."""
    deadline = monotonic() + time_limit

    def check():
        if cancelled and cancelled():
            raise InterruptedError('已取消一键推荐。')
        if monotonic() >= deadline:
            raise TimeoutError('搜索超时，未完成钩爪档位和器皿比较。请缩小范围后重试。')

    check()
    if not isinstance(hook, str) or hook not in HOOK_MODES:
        raise ValueError('追踪者钩爪偏好无效，请重新选择。')
    cfg = normalize_goal(goal)
    if cfg['beast_claw']:
        raise ValueError('追踪者不能使用复仇者的必带兽爪条件。')
    rules = shared.Rules([] if required_groups is None else required_groups)
    grades = shared.Grades(presets, scoring_config, True, base='build_W5_fist_')
    for scores in grades.maps.values():
        for name in list(scores):
            if name.startswith('【') and not name.startswith('【追踪者】'):
                del scores[name]
    required = require_red or cfg['curse_policy'] == 'force'
    items = [r for r in shared._inventory(relics) if r.get('official_id') not in rules.exclude
             and rules.exclude.isdisjoint(r['affixes'])]
    if required and not any(cycle.is_red(r) for r in items):
        return dict(status='missing_red', message='当前条件下没有可用的红安定「安定的遗志」。蓝安定不能替代。')
    cups = [(v, shared._slots(v, False), shared._slots(v, True)) for v in vessels
            if v['hero_en'] in ('Wylder', 'Any Nightfarer') and v.get('unlocked', True)]
    if not cups:
        return dict(status='infeasible', message='当前没有可用的追踪者或通用器皿。')
    if progress:
        progress(f'正在核对 {len(cups)} 个器皿的钩爪组合、拳头改池和虚血…')
    # If the best possible tier already has a clean solution, adding risky
    # cards cannot improve it. Only run the larger search when it might win.
    ceiling = _hooks({n for item in items for n in item['affixes']}) if hook == 'auto' else _TIERS.index(hook)
    clean = [item for item in items if not grades.risky(item)]
    for candidates in (clean, items):
        inventory = _Inventory(candidates, rules, check, grades)
        pool = _Pool(hook, cfg)
        for block in shared._legal_blocks(inventory, cups, rules, cfg, True, required,
                                          check, required_roles=_RALLY):
            pool.add(*block, check)
        check()
        if len(clean) == len(items) or (pool.best and pool.best[0] == ceiling):
            break
    if pool.best is None:
        label = HOOK_MODES[hook] + '：' if hook != 'auto' else ''
        red = '红安定、' if required else ''
        return dict(status='infeasible', message=f'{label}无法同时满足{red}拳头改池生效、虚血、槽色及当前硬条件。未放宽要求。')
    if progress:
        progress('正在比较收招后的一击和连续两击…')
    answer = shared._expand(pool, inventory, grades, check)
    check()
    return _result(answer, cups, grades, hook, pool.best, require_red, cfg, rules)