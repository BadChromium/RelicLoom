"""Order-free relic optimization with user-defined AND/OR requirements."""
import itertools
import json
import math
from collections import Counter

import numpy as np

from core.official_relics import identify_official_relic
from core.relic_scoring import normalize_scoring, normalize_affix_tiers
from core.utils import get_resource_path

COLORS = {'Red': '红', 'Blue': '蓝', 'Green': '绿', 'Yellow': '黄'}
HEROES = {'追踪者':'Wylder','守护者':'Guardian','铁之眼':'Ironeye','女爵':'Duchess',
          '无赖':'Raider','复仇者':'Revenant','隐士':'Recluse','执行者':'Executor',
          '学者':'Scholar','送葬者':'Undertaker'}
# Same-name effects confirmed stackable in the 1.03.5 reference table.
REPEATABLE = {
    '使用圣杯瓶时，降低减伤率',
    '信仰+1',
    '信仰+2',
    '信仰+3',
    '减少专注值消耗',
    '减少专注值消耗+1',
    '减少专注值消耗+2',
    '减少获得的卢恩',
    '出击时，会持有兽骨毒飞刀',
    '出击时，会持有圣水壶',
    '出击时，会持有圣油脂',
    '出击时，会持有块状重力石',
    '出击时，会持有坚盾油脂',
    '出击时，会持有大刺破露滴',
    '出击时，会持有小型随身包包',
    '出击时，会持有岩刺破露滴',
    '出击时，会持有崩裂辉石',
    '出击时，会持有带圣破露滴',
    '出击时，会持有带火破露滴',
    '出击时，会持有带雷破露滴',
    '出击时，会持有带魔力破露滴',
    '出击时，会持有投掷匕首',
    '出击时，会持有振奋香',
    '出击时，会持有斑斓硬露滴',
    '出击时，会持有毒发喷雾',
    '出击时，会持有涌红结晶露滴',
    '出击时，会持有涌绿结晶露滴',
    '出击时，会持有漫红结晶露滴',
    '出击时，会持有火油脂',
    '出击时，会持有火焰壶',
    '出击时，会持有火花香',
    '出击时，会持有爆裂结晶露滴',
    '出击时，会持有狂热香药',
    '出击时，会持有珍珠泡状露滴',
    '出击时，会持有珍珠硬露滴',
    '出击时，会持有红泡状露滴',
    '出击时，会持有红漩泡状露滴',
    '出击时，会持有红结晶露滴',
    '出击时，会持有细枝破露滴',
    '出击时，会持有结晶飞刀',
    '出击时，会持有蓝秘密露滴',
    '出击时，会持有蓝结晶露滴',
    '出击时，会持有连刺破露滴',
    '出击时，会持有酸蚀喷雾',
    '出击时，会持有铁壶香药',
    '出击时，会持有铅化硬露滴',
    '出击时，会持有雷油脂',
    '出击时，会持有雷电壶',
    '出击时，会持有风结晶露滴',
    '出击时，会持有魅惑树枝',
    '出击时，会持有魔力壶',
    '出击时，会持有魔力油脂',
    '力气+1',
    '力气+2',
    '力气+3',
    '受到损伤时，会累积中毒量表',
    '受到损伤时，会累积催眠量表',
    '受到损伤时，会累积冻伤量表',
    '受到损伤时，会累积出血量表',
    '受到损伤时，会累积发狂量表',
    '受到损伤时，会累积死亡量表',
    '受到损伤时，会累积猩红腐败量表',
    '增加自己与我方人物获得的卢恩',
    '延长魔法、祷告的有效时间',
    '引发异常状态发狂后，能持续恢复专注值',
    '强化卡利亚剑的魔法',
    '强化咆哮与吐息',
    '强化巨人火焰的祷告',
    '强化挖石的魔法',
    '强化狩猎神祇的祷告',
    '强化王城古龙信仰的祷告',
    '强化癫火的祷告',
    '强化祷告',
    '强化祷告+1',
    '强化祷告+2',
    '强化结晶人的魔法',
    '强化致命一击',
    '强化荆棘的魔法',
    '强化调香术',
    '强化调香术+1',
    '强化轻攻击的第一记攻击',
    '强化辉剑的魔法',
    '强化重力的魔法',
    '强化野兽的祷告',
    '强化防御反击',
    '强化防御反击+1',
    '强化防御反击+2',
    '强化隐形的魔法',
    '强化魔法',
    '强化魔法+1',
    '强化魔法+2',
    '强化黄金律法基本主义的祷告',
    '强化龙飨的祷告',
    '强韧度+1',
    '强韧度+2',
    '强韧度+3',
    '感应+1',
    '感应+2',
    '感应+3',
    '持续减少血量',
    '持续恢复专注值',
    '持续恢复血量',
    '提升使用辉石、重力石道具的攻击力',
    '提升使用辉石、重力石道具的攻击力+1',
    '提升刀的攻击力',
    '提升刺剑的攻击力',
    '提升双头剑的攻击力',
    '提升双手共持时，造成失去平衡的能力',
    '提升双手各持时，造成失去平衡的能力',
    '提升圣属性减伤率',
    '提升圣属性减伤率+1',
    '提升圣属性减伤率+2',
    '提升圣属性攻击力',
    '提升圣属性攻击力+1',
    '提升圣属性攻击力+2',
    '提升圣属性攻击力+3',
    '提升圣属性攻击力+4',
    '提升圣杯瓶恢复量',
    '提升大剑的攻击力',
    '提升大斧的攻击力',
    '提升大曲剑的攻击力',
    '提升大槌的攻击力',
    '提升大矛的攻击力',
    '提升对中毒的抵抗力',
    '提升对中毒的抵抗力+1',
    '提升对中毒的抵抗力+2',
    '提升对催眠的抵抗力',
    '提升对催眠的抵抗力+1',
    '提升对催眠的抵抗力+2',
    '提升对冻伤的抵抗力',
    '提升对冻伤的抵抗力+1',
    '提升对冻伤的抵抗力+2',
    '提升对出血的抵抗力',
    '提升对出血的抵抗力+1',
    '提升对出血的抵抗力+2',
    '提升对发狂的抵抗力',
    '提升对发狂的抵抗力+1',
    '提升对发狂的抵抗力+2',
    '提升对死亡的抵抗力',
    '提升对猩红腐败的抵抗力',
    '提升对腐败的抵抗力+1',
    '提升对腐败的抵抗力+2',
    '提升对骤死的抵抗力+1',
    '提升对骤死的抵抗力+2',
    '提升属性减伤率',
    '提升属性减伤率+1',
    '提升属性减伤率+2',
    '提升属性攻击力',
    '提升属性攻击力+1',
    '提升属性攻击力+2',
    '提升弓的攻击力',
    '提升战技攻击力',
    '提升戟的攻击力',
    '提升投掷壶的攻击力',
    '提升投掷壶的攻击力+1',
    '提升投掷小刀的攻击力',
    '提升投掷小刀的攻击力+1',
    '提升拳头的攻击力',
    '提升斧的攻击力',
    '提升曲剑的攻击力',
    '提升槌的攻击力',
    '提升火属性减伤率',
    '提升火属性减伤率+1',
    '提升火属性减伤率+2',
    '提升火属性攻击力',
    '提升火属性攻击力+1',
    '提升火属性攻击力+2',
    '提升火属性攻击力+3',
    '提升火属性攻击力+4',
    '提升物理减伤率',
    '提升物理减伤率+1',
    '提升物理减伤率+2',
    '提升物理攻击力',
    '提升物理攻击力+1',
    '提升物理攻击力+2',
    '提升物理攻击力+3',
    '提升物理攻击力+4',
    '提升特大剑的攻击力',
    '提升特大武器的攻击力',
    '提升直剑的攻击力',
    '提升矛的攻击力',
    '提升短剑的攻击力',
    '提升软鞭的攻击力',
    '提升近战攻击力',
    '提升连枷的攻击力',
    '提升重刺剑的攻击力',
    '提升钩爪的攻击力',
    '提升镰刀的攻击力',
    '提升长矛的攻击力',
    '提升雷属性减伤率',
    '提升雷属性减伤率+1',
    '提升雷属性减伤率+2',
    '提升雷属性攻击力',
    '提升雷属性攻击力+1',
    '提升雷属性攻击力+2',
    '提升雷属性攻击力+3',
    '提升雷属性攻击力+4',
    '提升魔力属性减伤率',
    '提升魔力属性减伤率+1',
    '提升魔力属性减伤率+2',
    '提升魔力属性攻击力',
    '提升魔力属性攻击力+1',
    '提升魔力属性攻击力+2',
    '提升魔力属性攻击力+3',
    '提升魔力属性攻击力+4',
    '智力+1',
    '智力+2',
    '智力+3',
    '濒死时，降低血量上限',
    '灵巧+1',
    '灵巧+2',
    '灵巧+3',
    '生命力+1',
    '生命力+2',
    '生命力+3',
    '缩短技艺的冷却时间+1',
    '缩短技艺的冷却时间+2',
    '缩短技艺的冷却时间+3',
    '耐力+1',
    '耐力+2',
    '耐力+3',
    '自然累积绝招量表+1',
    '自然累积绝招量表+2',
    '自然累积绝招量表+3',
    '血量偏低时，能提升减伤率',
    '血量没有全满时，累积中毒量表',
    '血量没有全满时，累积猩红腐败量表',
    '血量没有全满时，降低攻击力',
    '连续攻击时，恢复专注值',
    '连续闪避时，降低减伤率',
    '闪避后的当下，降低减伤率',
    '附加属性攻击力时，能提升属性攻击力',
    '降低信仰、力气',
    '降低力气、智力',
    '降低圣杯瓶恢复量',
    '降低对所有异常状态的抵抗力',
    '降低属性减伤率',
    '降低智力、灵巧',
    '降低灵巧、信仰',
    '降低物理减伤率',
    '降低生命力、感应',
    '降低绝招量表累积量',
    '集中力+1',
    '集中力+2',
    '集中力+3',
}
DEEP_REPEATABLE = {
    '提升专注值上限',
    '提升精力上限',
    '提升血量上限',
}

def _is_repeatable(mode, affix):
    return affix in REPEATABLE or (mode == "deepnight" and affix in DEEP_REPEATABLE)

VAMP = ('受到损伤的当下，能通过攻击恢复部分血量',
        '受到损伤的当下，能通过攻击恢复部分血量+1',
        '受到损伤的当下，能通过攻击恢复部分血量+2')


def _initial_kind(name):
    if name.startswith('通过潜在能力，能比较容易找到'):
        return '武器池'
    for kind in ('战技', '魔法', '祷告'):
        if name.startswith('出击时，武器' + kind + '改为'):
            return kind
    return None


def load_catalog():
    with open(get_resource_path('data/build_requirements.json'), encoding='utf-8') as f:
        builds = json.load(f)['builds']
    with open(get_resource_path('data/vessels.json'), encoding='utf-8') as f:
        vessels = json.load(f)
    return builds, vessels


def _slots(text):
    return [COLORS.get(part.strip(), '*') for part in text.split(',')]


def _score_map(preset, general, scoring, mode):
    inherited, _ = normalize_affix_tiers(general or {'affixes': []})
    local, _ = normalize_affix_tiers(preset or {'affixes': []})
    tiers = {**inherited, **local}
    for name in (preset or {}).get('excluded_affixes', []):
        tiers.pop(name, None)
    return {name: (scoring[mode]['positive'][tier] if tier in scoring[mode]['positive']
                   else scoring['deepnight']['negative'][tier]) for name, tier in tiers.items()}


def _find_preset(presets, mode, identifier):
    general = presets.normal_general if mode == 'normal' else presets.deepnight_general
    dedicated = (presets.normal_dedicated if mode == 'normal'
                 else presets.deepnight_whitelist_dedicated)
    return general if identifier in (None, 'general') else dedicated.get(identifier)


def _satisfies(relic, entry):
    if entry.get('kind') == 'official':
        return (relic['relic_type'] == 'normal' and
                relic.get('official_id') == entry.get('id'))
    return (entry.get('kind') == 'affix' and
            entry.get('name') in relic['affixes'])


def _prefilter_candidates(candidates, vessels, modes, groups):
    """Only remove impossible cups/items; zero-score fillers remain eligible.

    Tests here are necessary conditions, not a substitute for joint constraint
    solving. In particular, equal-color slots and initial effects keep their order.
    """
    counts = {mode: Counter(r['color'] for r in candidates if r['relic_type'] == mode)
              for mode in modes}
    group_matches = [{i for i, r in enumerate(candidates)
                      if any(_satisfies(r, entry) for entry in group)} for group in groups]
    possible = []; usable = set()
    for vessel in vessels:
        palettes = {mode: _slots(vessel['normal_en' if mode == 'normal' else 'deep_en']) for mode in modes}
        if any(sum(counts[mode].values()) < 3 or
               any(counts[mode][color] < needed for color, needed in Counter(
                   c for c in palettes[mode] if c != '*').items()) for mode in modes):
            continue
        fitting = {i for i, r in enumerate(candidates)
                   if '*' in palettes[r['relic_type']] or r['color'] in palettes[r['relic_type']]}
        if any(not (matched & fitting) for matched in group_matches):
            continue
        possible.append(vessel); usable.update(fitting)
    return [r for i, r in enumerate(candidates) if i in usable], possible


def _minimum_points(score, ratio):
    # The UI supplies decimal percentages, not approximate cutoffs: a
    # 55% floor on 100 points must not round up to 56 via binary floats.
    from decimal import Decimal
    return math.ceil(int(score) * Decimal(str(ratio))) if score >= 0 else score


def optimize(build, relics, vessels, presets, scoring_config, *,
             normal_preset_id=None, deepnight_preset_id=None,
             required_groups=None, min_ratio=0.75, max_alternatives=5,
             time_limit=5, page_size=None, excluded_combinations=(), anchor_score=None,
             cancelled=None, solution_callback=None, progress=None, solver_threads=1,
             goal=None, anchor_damage=None):
    """Search for score, or prove the damage ceiling before ranking eligible sets.

    Requirement groups are joined by AND; entries within a group use OR.
    Legacy build requirements do not constrain this search.
    HiGHS shares a process-wide scheduler. Match the GUI worker's one thread
    for direct calls. Only the isolated deep worker requests two threads.
    """
    if page_size is None:
        # Keep the legacy return shape while using the same proven K-best search.
        page = optimize(
            build, relics, vessels, presets, scoring_config,
            normal_preset_id=normal_preset_id, deepnight_preset_id=deepnight_preset_id,
            required_groups=required_groups, min_ratio=min_ratio, time_limit=time_limit,
            page_size=max(0, max_alternatives) + 1, solver_threads=solver_threads,
            goal=goal, anchor_damage=anchor_damage, cancelled=cancelled, progress=progress)
        if not page or not page['solutions']:
            return None
        best, *alternatives = page['solutions']
        return dict(best, alternatives=alternatives, min_ratio=min_ratio,
                    min_score=page['min_score'], objective=page['objective'],
                    peak_damage=page['peak_damage'], damage_floor=page['damage_floor'],
                    scene=page['scene'], normal_preset_id=normal_preset_id,
                    deepnight_preset_id=deepnight_preset_id)
    if not 0 <= min_ratio <= 1:
        raise ValueError('最低比例须在 0% 到 100% 之间')
    from scipy.optimize import Bounds, LinearConstraint, milp
    from core.loadout_constraints import CombatRows, LOG_SCALE
    from core.loadout_goals import CombatModel, CLAW, ALIASES
    from core.loadout_metrics import Metrics
    from scipy.sparse import csr_matrix, vstack
    groups = required_groups or []
    if not isinstance(groups, list) or any(not isinstance(g, list) or not g for g in groups):
        raise ValueError('必备条件格式无效')
    if any(len({bool(e.get('exclude', False)) for e in g}) != 1 for g in groups):
        raise ValueError('同一条件组不能混合正向和反向条件')
    if goal is not None:
        groups = [[dict(e, name=ALIASES[e['name']]) if e.get('kind') == 'affix'
                   and e.get('name') in ALIASES else e for e in group] for group in groups]
        relics = (dict(r, affixes=[ALIASES.get(n, n) for n in r['affixes']])
                  if any(n in ALIASES for n in r.get('affixes', ())) else r for r in relics)
    excluded_entries = [e for g in groups for e in g if e.get('exclude', False)]
    groups = [g for g in groups if not g[0].get('exclude', False)]
    scoring = normalize_scoring(scoring_config)
    normal_preset_id = normal_preset_id or 'build_' + build['id'] + '_normal'
    deepnight_preset_id = deepnight_preset_id or 'build_' + build['id'] + '_deepnight'
    active_modes = [mode for mode, identifier in
                    (('normal', normal_preset_id), ('deepnight', deepnight_preset_id))
                    if identifier != 'none']
    if not active_modes:
        raise ValueError('请至少选择一种遗物流派')
    candidates = [dict(r, official_id=identify_official_relic(r)) for r in relics
                  if r.get('relic_type') in active_modes and
                  r.get('color') in COLORS.values()]
    candidates = [r for r in candidates
                  if not any(_satisfies(r, e) for e in excluded_entries)]
    if any(sum(r['relic_type'] == mode for r in candidates) < 3 for mode in active_modes):
        return None
    matching_vessels = [v for v in vessels if v['hero_en'] in
                        (HEROES[build['hero']], 'Any Nightfarer')]
    original_count, original_cups = len(candidates), len(matching_vessels)
    candidates, matching_vessels = _prefilter_candidates(candidates, matching_vessels, active_modes, groups)
    if progress is not None:
        progress(f'预筛选：候选遗物 {original_count}→{len(candidates)} 件，器皿 {original_cups}→{len(matching_vessels)} 个')
    if not matching_vessels:
        return None
    general = {'normal': presets.normal_general, 'deepnight': presets.deepnight_general}
    selected_presets = {
        'normal': (_find_preset(presets, 'normal', normal_preset_id)
                   if 'normal' in active_modes else None),
        'deepnight': (_find_preset(presets, 'deepnight', deepnight_preset_id)
                      if 'deepnight' in active_modes else None),
    }
    if any(not selected_presets[mode] for mode in active_modes):
        return None
    score_maps = {mode: _score_map(selected_presets[mode], general[mode], scoring, mode)
                  for mode in active_modes}
    official_scores = dict((general['normal'] or {}).get('official_scores', {}))
    if 'normal' in active_modes:
        official_scores.update(selected_presets['normal'].get('official_scores', {}))
    negatives = dict(scoring['negative_tiers'])
    negatives.update((general['deepnight'] or {}).get('negative_tiers', {}))
    if 'deepnight' in active_modes:
        negatives.update(selected_presets['deepnight'].get('negative_tiers', {}))
        # A native negative graded as positive still has one score per copy.
        # Older presets may also list it among the ordinary positive affixes.
        for name in negatives:
            score_maps['deepnight'].pop(name, None)
    if any(not any(_satisfies(r, item) for r in candidates for item in group)
           for group in groups):
        return None

    model = None
    if goal is not None:
        model = CombatModel(Metrics(presets, scoring, normal_preset_id,
                                    deepnight_preset_id, build['hero']), goal)
    objective = model.cfg['mode'] if model else 'score'
    if anchor_damage is not None and (not math.isfinite(anchor_damage) or anchor_damage <= 0):
        raise ValueError('续搜倍率无效')
    # Only genuinely per-occurrence points can be pooled by sum. Score caps,
    # initial overrides, hard conditions and scenario effects stay distinct.
    direct = {mode: {name: value for name, value in points.items()
                     if _is_repeatable(mode, name) or value < 0}
              for mode, points in score_maps.items()}
    if 'deepnight' in direct:
        rates = {**scoring['deepnight']['negative'], **scoring['deepnight']['positive']}
        direct['deepnight'].update({name: rates.get(grade, 0) for name, grade in negatives.items()})
    from core.loadout_cohorts import Cohorts
    cohorts = Cohorts(candidates, score_maps, direct, official_scores, groups, model)
    candidates = cohorts.representatives
    n = len(candidates)
    effects = {}
    required_initials = {entry['name'] for group in groups for entry in group
                         if entry.get('kind') == 'affix' and _initial_kind(entry.get('name', ''))}
    if model and model.cfg['beast_claw']:
        required_initials.add(CLAW)
    for i, relic in enumerate(candidates):
        mode = relic['relic_type']
        # Keep MILP column order stable across processes, including tied optima.
        for affix in dict.fromkeys(relic['affixes']):
            required_initial = affix in required_initials
            if mode == 'deepnight' and affix in negatives and not required_initial:
                continue
            points = score_maps[mode].get(affix)
            if required_initial or (points is not None and points >= 0 and not _is_repeatable(mode, affix)):
                # Unscored required replacements still need an activation
                # variable; their presence alone cannot satisfy the condition.
                effects.setdefault((mode, affix), (max(0, points or 0), []))[1].append(i)
    effect_keys = list(effects)
    # Each group consumes one occurrence, independently from scoring deduplication.
    allocations = []
    for g, group in enumerate(groups):
        seen = set()
        for entry in group:
            key = (entry['kind'], entry.get('id') if entry['kind'] == 'official' else entry.get('name'))
            if key not in seen:
                allocations.append((g, key, entry))
                seen.add(key)
    offset = n + len(effect_keys)
    slot_offset = offset + len(allocations)
    initial_keys = [j for j, (_,name) in enumerate(effect_keys) if _initial_kind(name)]
    # Assignment only depends on mode, colour and the initial effects which
    # could be selected or block a later slot. Keep x_i per physical relic;
    # for each interchangeable pool, its selected count equals the number of
    # occupied positions. The bijection is recovered after solving.
    initial_names = {effect_keys[j][1] for j in initial_keys}
    kinds = {_initial_kind(name) for name in initial_names}
    pools = {}
    for i, relic in enumerate(candidates):
        signature = frozenset((kind, name if name in initial_names else None)
                              for name in relic['affixes']
                              if (kind := _initial_kind(name)) in kinds)
        key = relic['relic_type'], relic['color'], signature
        pools.setdefault(key, []).append(i)
    members = list(pools.values())
    pool_of = {i: p for p, group in enumerate(members) for i in group}
    representatives = [group[0] for group in members]
    initial_offset = slot_offset + 3*len(pools)
    combat = CombatRows(initial_offset + 3*len(initial_keys), candidates, model)
    length = combat.length
    def slot_var(i, position):
        return slot_offset + 3*pool_of[i] + position

    cost = np.zeros(length)
    if combat.credit is not None:
        cost[combat.credit] = -model.cfg['synergy']
    for j, key in enumerate(effect_keys):
        cost[n+j] = -effects[key][0]
    for i, relic in enumerate(candidates):
        mode = relic['relic_type']
        cost[i] -= sum(direct[mode].get(name, 0) for name in relic['affixes'])
        if mode == 'normal' and str(relic.get('official_id')) in official_scores:
            target = official_scores[str(relic['official_id'])]
            intrinsic = sum(score_maps['normal'].get(a, 0) for a in set(relic['affixes']))
            cost[i] -= target - intrinsic

    base_rows, base_lows, base_highs = [], [], []
    def add(rows, lows, highs, coeff, lo=-np.inf, hi=np.inf):
        rows.append(csr_matrix(coeff.reshape(1, -1))); lows.append(lo); highs.append(hi)
    for mode in active_modes:
        coeff = np.zeros(length)
        for i, relic in enumerate(candidates):
            if relic['relic_type'] == mode:
                coeff[i] = 1
        add(base_rows, base_lows, base_highs, coeff, 3, 3)
    for g in range(len(groups)):
        coeff = np.zeros(length)
        for j, (owner, _, _) in enumerate(allocations):
            if owner == g:
                coeff[offset+j] = 1
        add(base_rows, base_lows, base_highs, coeff, 1, 1)
    for key in {key for _, key, _ in allocations}:
        coeff = np.zeros(length)
        for j, (_, entry_key, _) in enumerate(allocations):
            if entry_key == key:
                coeff[offset+j] = 1
        if key[0] == 'affix' and _initial_kind(key[1]):
            for j, (_, name) in enumerate(effect_keys):
                if name == key[1]:coeff[n+j] = -1
        else:
            for i, relic in enumerate(candidates):
                coeff[i] = -(relic['affixes'].count(key[1]) if key[0] == 'affix' else
                             int(relic['relic_type'] == 'normal' and relic.get('official_id') == key[1]))
        add(base_rows, base_lows, base_highs, coeff, hi=0)
    for j, key in enumerate(effect_keys):
        coeff = np.zeros(length); coeff[n+j] = 1
        for i in effects[key][1]:
            coeff[i] -= 1
        add(base_rows, base_lows, base_highs, coeff, hi=0)
    by_name = {}
    for j, (_, name) in enumerate(effect_keys):
        by_name.setdefault(name, []).append(n+j)
    if model and model.cfg['beast_claw']:
        if not by_name.get(CLAW):
            return None
        coeff = np.zeros(length)
        coeff[by_name[CLAW]] = 1
        add(base_rows, base_lows, base_highs, coeff, 1, 1)
    for indices in by_name.values():
        if len(indices) > 1:
            coeff = np.zeros(length); coeff[indices] = 1
            add(base_rows, base_lows, base_highs, coeff, hi=1)
    for stronger in VAMP[1:]:
        indices = by_name.get(VAMP[0], []) + by_name.get(stronger, [])
        if indices:
            coeff = np.zeros(length); coeff[indices] = 1
            add(base_rows, base_lows, base_highs, coeff, hi=1)
    weapon_buffs = [j for name, indices in by_name.items()
                    if name.startswith('装备三把以上类别为') and '提升攻击力' in name
                    for j in indices]
    if len(weapon_buffs) > 1:
        coeff = np.zeros(length); coeff[weapon_buffs] = 1
        add(base_rows, base_lows, base_highs, coeff, hi=1)

    # A chosen relic occupies one compatible slot; each slot holds one relic.
    for group in members:
        coeff = np.zeros(length); coeff[group] = -1
        for pos in range(3): coeff[slot_var(group[0],pos)] = 1
        add(base_rows, base_lows, base_highs, coeff, 0, 0)
    for mode in active_modes:
        for pos in range(3):
            coeff = np.zeros(length)
            for i in representatives:
                if candidates[i]['relic_type'] == mode: coeff[slot_var(i,pos)] = 1
            add(base_rows, base_lows, base_highs, coeff, 1, 1)
    for k,j in enumerate(initial_keys):
        mode,name = effect_keys[j]
        kind = _initial_kind(name)
        coeff = np.zeros(length); coeff[n+j] = -1
        for pos in range(3): coeff[initial_offset+3*k+pos] = 1
        add(base_rows, base_lows, base_highs, coeff, 0, 0)
        for pos in range(3):
            z = initial_offset+3*k+pos
            coeff = np.zeros(length); coeff[z] = 1
            for i in effects[(mode,name)][1]: coeff[slot_var(i,pos)] = -1
            add(base_rows, base_lows, base_highs, coeff, hi=0)
            # Any earlier replacement of this kind, even an unscored one, blocks it.
            coeff = np.zeros(length); coeff[z] = 6
            rank = (3 if mode == 'deepnight' else 0) + pos
            for i in representatives:
                r = candidates[i]
                if not any(_initial_kind(a)==kind for a in r['affixes']): continue
                for earlier in range(3):
                    if (3 if r['relic_type']=='deepnight' else 0)+earlier < rank:
                        coeff[slot_var(i,earlier)] = 1
            add(base_rows, base_lows, base_highs, coeff, hi=6)
    for kind in ('战技','魔法','祷告','武器池'):
        coeff = np.zeros(length)
        for j in initial_keys:
            if _initial_kind(effect_keys[j][1])==kind: coeff[n+j]=1
        add(base_rows, base_lows, base_highs, coeff, hi=1)

    for first, following in cohorts.precedences:
        coeff = np.zeros(length)
        coeff[first], coeff[following] = 1, -1
        add(base_rows, base_lows, base_highs, coeff, lo=0)
    for coefficients, lo, hi in combat.rows:
        coeff = np.zeros(length)
        for i, value in coefficients.items():
            coeff[i] = value
        add(base_rows, base_lows, base_highs, coeff, lo, hi)
    damage = np.zeros(length)
    for i, value in combat.damage.items():
        damage[i] = value
    # Integer preference points first. The sum of absolute log coefficients
    # bounds the difference between ANY two binary assignments; a tie-break
    # can never compensate for the loss of even a single preference point.
    ranked = cost if objective == 'score' else cost - damage / (2 * max(1, abs(damage).sum()))
    damage_floor = None

    # Retain immutable constraints and sparse exclusions for this search session.
    base_matrix = vstack(base_rows, format='csc')
    candidate_index = {r['id']: i for i, r in enumerate(candidates)}
    exclusion_rows = {}
    vessel_bounds = {}
    risk_cuts = []
    relaxed = None
    tightened = set()

    def solve_vessel(vessel, excluded=(), minimum=None, *, ceiling=False, pinned=None):
        if cancelled is not None and cancelled():
            raise InterruptedError('搜索已停止，已完成的批次仍可查看。')
        if progress is not None and pinned is None:
            progress(('正在求解倍率上限：' if ceiling else '正在求解：') + vessel.get('name', vessel['name_en']))
        rows = [base_matrix]; lows = list(base_lows); highs = list(base_highs)
        name = vessel['name_en']
        if name not in vessel_bounds:
            upper = np.ones(length)
            for i in representatives:
                relic = candidates[i]
                slots = _slots(vessel['normal_en' if relic['relic_type']=='normal' else 'deep_en'])
                for pos,color in enumerate(slots):
                    if color != '*' and color != relic['color']: upper[slot_var(i,pos)] = 0
            vessel_bounds[name] = upper
        upper = vessel_bounds[name]
        if relaxed is not None and name not in tightened:
            bounds = relaxed.for_vessel(vessel, active_modes)
            upper[:n] = np.asarray(bounds) >= damage_floor - 1e-10
            tightened.add(name)
        lower = 0
        if pinned is not None:
            # Verify the same constraints, including effective slot order and
            # safety. Other candidates are impossible by the count equations.
            lower = np.zeros(length)
            lower[list(pinned)] = 1
        for selected_ids in excluded:
            key = frozenset(selected_ids)
            if key not in exclusion_rows:
                indices = [candidate_index[i] for i in key if i in candidate_index]
                exclusion_rows[key] = csr_matrix((np.ones(len(indices)),
                    ([0]*len(indices), indices)), shape=(1, length))
            rows.append(exclusion_rows[key]); lows.append(-np.inf); highs.append(3 * len(active_modes) - 1)
        if minimum is not None:
            add(rows, lows, highs, cost.copy(), hi=-minimum)
        if damage_floor is not None:
            add(rows, lows, highs, damage, lo=LOG_SCALE * math.log(damage_floor) - 1e-9)
        options = {'time_limit': time_limit, 'mip_rel_gap': 0.0}
        if solver_threads is not None:
            options['threads'] = solver_threads
        # SciPy forwards this native HiGHS option, while emitting a warning.
        import warnings
        from time import monotonic
        deadline = monotonic() + time_limit
        pending_cuts = risk_cuts
        while True:
            for coeff, lo, hi in pending_cuts:
                add(rows, lows, highs, coeff, lo, hi)
            options['time_limit'] = max(0, deadline - monotonic())
            with warnings.catch_warnings():
                warnings.filterwarnings('ignore', message="Unrecognized options detected:.*threads.*", category=RuntimeWarning)
                result = milp(-damage if ceiling else ranked, integrality=np.ones(length),
                              bounds=Bounds(lower, upper),
                              constraints=LinearConstraint(vstack(rows, format='csc'), lows, highs),
                              options=options)
            if cancelled is not None and cancelled():
                raise InterruptedError('搜索已停止，已完成的批次仍可查看。')
            if result.status == 2:
                return None
            if result.status != 0 or result.x is None:
                raise RuntimeError(f"高脚杯 {vessel['name_en']} 未能证明最优：{result.message}")
            pending_cuts = []
            for coefficients, lo, hi in combat.separate(result.x):
                coeff = np.zeros(length)
                for i, value in coefficients.items():
                    coeff[i] = value
                pending_cuts.append((coeff, lo, hi))
            if not pending_cuts:
                break
            risk_cuts.extend(pending_cuts)
            if monotonic() >= deadline:
                raise RuntimeError('受击安全线尚未完成验证，请调整时间上限。')
        selected_indices = [i for i in range(n) if result.x[i]>0.5]
        if ceiling:
            value = model.evaluate([candidates[i] for i in selected_indices])['damage']
            if abs(LOG_SCALE * math.log(value) + result.fun) > 1e-6:
                raise RuntimeError('伤害倍率与模型不一致，已停止搜索')
            return value
        positions = {}
        for group in members:
            selected_group = [i for i in group if result.x[i] > .5]
            occupied = [pos for pos in range(3) if result.x[slot_var(group[0], pos)] > .5]
            positions.update(zip(selected_group, occupied, strict=True))
        display_order = [candidates[i] for i in sorted(selected_indices,
                         key=lambda i:(candidates[i]['relic_type']=='deepnight',positions[i]))]
        breakdown = {i: {affix: 0 for affix in candidates[i]['affixes']}
                     for i in selected_indices}
        adjustments = {i: 0 for i in selected_indices}
        for j, (mode, affix) in enumerate(effect_keys):
            if result.x[n+j] <= 0.5:
                continue
            owner = next((i for r in display_order for i in effects[(mode, affix)][1]
                          if i in breakdown and candidates[i]['id'] == r['id']), None)
            if owner is not None:
                breakdown[owner][affix] += effects[(mode, affix)][0]
        if combat.credit is not None and result.x[combat.credit] > .5:
            i, name = next((i, a) for i in selected_indices for a in candidates[i]['affixes']
                           if a in model.survival.active)
            breakdown[i][name] += model.cfg['synergy']
        selected = []
        for i in selected_indices:
            relic = candidates[i]
            mode = relic['relic_type']
            for affix in relic['affixes']:
                breakdown[i][affix] += direct[mode].get(affix, 0)
            if mode == 'normal' and str(relic.get('official_id')) in official_scores:
                intrinsic = sum(score_maps['normal'].get(a, 0) for a in set(relic['affixes']))
                adjustments[i] = official_scores[str(relic['official_id'])] - intrinsic
            selected.append(dict(relic, affix_points=breakdown[i],
                                 official_adjustment=adjustments[i],
                                 score_contribution=sum(breakdown[i].values()) + adjustments[i]))
        # Use the feasible order that actually activates the scored initial effects.
        by_id = {item['id']: item for item in selected}
        for mode in active_modes:
            slots = _slots(vessel['normal_en' if mode == 'normal' else 'deep_en'])
            assignment = [by_id[r['id']] for r in display_order if r['relic_type'] == mode]
            for position, item in enumerate(assignment):
                item['slot_index'] = position
                item['slot_color'] = slots[position]
        first_initial = {}
        for original in display_order:
            item = by_id[original['id']]
            item['initial_effect_status'] = {}
            for name in item['affixes']:
                kind = _initial_kind(name)
                if kind:
                    item['initial_effect_status'][name] = '生效' if kind not in first_initial else '被左侧覆盖，不计分'
                    first_initial.setdefault(kind,name)
        selected.sort(key=lambda item: (item['relic_type'] == 'deepnight', item['slot_index']))
        points = sum(item['score_contribution'] for item in selected)
        if points != round(-cost @ result.x):
            raise RuntimeError('综合分核验失败，已停止搜索')
        result_row = {'score': points, 'vessel': vessel['name_en'],
                      'vessel_name': vessel.get('name', vessel['name_en']),
                      'weapon': '', 'relics': selected, 'status': 'optimal'}
        if model:
            values = model.evaluate(selected)
            if damage_floor is not None and (values['damage'] < damage_floor - 1e-10 or
                    abs(LOG_SCALE * math.log(values['damage']) - damage @ result.x) > 1e-6):
                raise RuntimeError('场景倍率未通过复算，已停止搜索')
            risk = values['risk']
            earned = (model.cfg['synergy'] if combat.credit is not None
                      and result.x[combat.credit] > .5 else 0)
            if risk['bonus'] != earned or not model.survival.permits(risk):
                raise RuntimeError('受击安全线或联动分复算不一致，已停止搜索')
            result_row['combat'] = values
        return result_row

    def metadata():
        return {'score': anchor_score, 'min_ratio': min_ratio, 'min_score': minimum,
                'objective': objective, 'peak_damage': anchor_damage,
                'damage_floor': damage_floor, 'scene': model.scene if model else ''}

    if page_size is not None:
        if page_size < 1:
            raise ValueError('每页方案数量须大于零')
        seen = {frozenset(ids) for ids in excluded_combinations}
        blocked = cohorts.exhausted(seen)
        minimum = None
        if objective != 'score':
            ceilings = {}
            if anchor_damage is None:
                # Proof covers all eligible vessels BEFORE page exclusions. Never
                # lower the threshold on page two or after a stopped worker.
                for vessel in matching_vessels:
                    value = solve_vessel(vessel, ceiling=True)
                    if value is not None:
                        ceilings[vessel['name_en']] = value
                if not ceilings:
                    return None
                anchor_damage = max(ceilings.values())
            fraction = 1 if objective == 'peak' else model.cfg['ratio'] / 100
            damage_floor = anchor_damage * fraction
            from core.loadout_bounds import DamageBounds
            must_claw = model.cfg['beast_claw'] or any(
                all(a.get('kind') == 'affix' and a.get('name') == CLAW for a in group)
                for group in groups)
            relaxed = DamageBounds(candidates, model, claw=must_claw)
            if ceilings:
                matching_vessels = [v for v in matching_vessels if
                                    ceilings.get(v['name_en'], 0) >= damage_floor - 1e-12]
        elif anchor_score is not None:
            minimum = _minimum_points(anchor_score, min_ratio)
        # 每只器皿始终保留已证明的最高分候选；弹出一套后只需更新该器皿。
        frontier = {v['name_en']: solve_vessel(v, blocked, minimum)
                    for v in matching_vessels}
        vessel_by_name = {v['name_en']: v for v in matching_vessels}
        batches = {}

        def advance(name):
            vessel = vessel_by_name[name]
            if page_size >= 32:
                from core.loadout_batch import ranked_sets, UseMILP
                if name not in batches:
                    batches[name] = ranked_sets(
                        vessel, active_modes, relaxed, damage_floor, vessel_bounds[name],
                        cohorts, cost[:n], effects, blocked,
                        lambda ids: solve_vessel(vessel, pinned=ids), cancelled, groups, minimum)
                if batches[name] is not None:
                    try:
                        return next(batches[name], None)
                    except UseMILP:
                        # Only fully consumed patterns were blocked. The next
                        # unrestricted solve still covers every unseen solution.
                        batches[name] = None
            return solve_vessel(vessel, blocked, minimum)
        solutions = []
        count = 0
        while count < page_size:
            available = [item for item in frontier.values() if item is not None]
            if not available:
                break
            current = max(available, key=lambda item: (
                item['score'], item['combat']['damage'] if objective != 'score' else 0))
            if anchor_score is None:
                anchor_score = current['score']
                if objective == 'score':
                    minimum = _minimum_points(anchor_score, min_ratio)
            if minimum is not None and current['score'] < minimum:
                break
            key = frozenset(relic['id'] for relic in current['relics'])
            if key not in blocked:
                for solution in cohorts.expand(current, seen, cancelled):
                    if count >= page_size:
                        # A real, unconsumed ID combination remains in this pattern.
                        break
                    seen.add(frozenset(relic['id'] for relic in solution['relics']))
                    count += 1
                    if solution_callback is None:
                        solutions.append(solution)
                    else:
                        # Publish before the next native solve, even for an incomplete batch.
                        solution_callback({**metadata(), 'solutions': [solution], 'has_more': True})
                        if count >= page_size:
                            return {**metadata(), 'solutions': [], 'has_more': True}
                else:
                    blocked.add(key)
                if key not in blocked:
                    break
            # 同一遗物组可能适配多只器皿；过期的器皿候选再次弹出时也会被跳过。
            name = current['vessel']
            frontier[name] = advance(name)
        for name, item in list(frontier.items()):
            while item is not None and frozenset(r['id'] for r in item['relics']) in blocked:
                item = advance(name)
            frontier[name] = item
        has_more = (any(item is not None and (minimum is None or item['score'] >= minimum)
                        for item in frontier.values()) if anchor_score is not None else False)
        return {**metadata(), 'solutions': solutions, 'has_more': has_more,
                'excluded_combinations': [sorted(ids) for ids in seen] if solution_callback is None else [],
                'normal_preset_id': normal_preset_id,
                'deepnight_preset_id': deepnight_preset_id}
