"""收招后的连续承伤阈值与无赖逐击模拟。相对阈值不是游戏胜率。"""
from __future__ import annotations

from itertools import chain, product
from typing import NamedTuple

import numpy as np

from core import loadout_survival as life
from core.loadout_optimizer import VAMP
from core.official_relics import identify_official_relic, load_official_relics

EPS = 1e-8
RED_ID = 112
WEAK = '【无赖】技艺命中敌人时，能降低对方的攻击力'
REGEN = '血量偏低时，包含周围我方人物缓慢恢复血量'
STEADY = '持续恢复血量'
COOLDOWNS = tuple(f'缩短技艺的冷却时间+{i}' for i in (1, 2, 3))
VIGOR = {name: 20 * value for name, value in life.VIGOR.items() if name.startswith('【无赖】')}
DEEP_HP = '<深夜血量>'
NAMES = (*life.FLAT, *VIGOR, life.HP, DEEP_HP, life.BLUE, life.KNOCK, WEAK,
         life.CHURCH, life.REVIVED, *VAMP[1:], REGEN, STEADY, *COOLDOWNS,
         *life.REDUCTION, *life.PERMANENT, *life.CURSES, life.RED)
INDEX = {name: i for i, name in enumerate(NAMES)}
ELEMENT = {'魔力': .86, '火': .76, '雷': .85, '圣': .83}


def is_red(item):
    """不能把蓝安定、同名词条、库存行号或已损坏的手填记录当成红安定。"""
    if item['relic_type'] != 'normal' or item['color'] != '红' or life.RED not in item['affixes']:
        return False
    explicit = item.get('official_id')
    if explicit is not None and (type(explicit) is not int or explicit != RED_ID):
        return False
    official = next(r for r in load_official_relics() if r['id'] == RED_ID)
    return (identify_official_relic(item) == RED_ID and
            sorted(item['affixes']) == sorted(official['affixes']))


def tokens(item, index=INDEX):
    deep = item['relic_type'] == 'deepnight'
    for name in item['affixes']:
        if name == life.ROLL_ALT:
            name = life.ROLL
        if name == life.RED and not is_red(item):
            continue
        if name in index:
            yield index[DEEP_HP if deep and name == life.HP else name]


def count_rows(rows, index=INDEX):
    # Each relic supplies at most six entries. No mixed-radix capacity assumption.
    return np.asarray([np.bincount(row, minlength=len(index)) for row in rows], dtype=np.int16)


def counts(loadouts):
    return count_rows([tuple(chain.from_iterable(map(tokens, gear))) for gear in loadouts])


def base_defenses(t, base_hp, vigor_effects):
    """共用遗物倍率；职业转换、基础血量由调用角色提供。"""
    vigor = sum(value * (t[name] > 0) for name, value in vigor_effects.items())
    flat = sum(value * t[name] for name, value in life.FLAT.items()) + 100 * (t[life.HP] > 0)
    rates = {k: np.ones(len(flat)) for k in (*life.ELEMENTS, '属性')}
    for name, (kind, factor) in life.REDUCTION.items():
        rates[kind] *= factor ** t[name]
    for name, (physical, elemental) in life.PERMANENT.items():
        rates['物理'] *= physical ** t[name]
        rates['属性'] *= elemental ** t[name]
    for key in ELEMENT:
        rates[key] *= rates['属性']
    return {
        **rates, 'vigor': vigor, 'flat': flat, 'mult': 1.1 ** t[DEEP_HP],
        'full': (base_hp + flat + vigor) * 1.1 ** t[DEEP_HP], 'low': t[life.BLUE],
        'knock': t[life.KNOCK] > 0, 'church': t[life.CHURCH] > 0,
        'revived': t[life.REVIVED],
        'red': t[life.RED] > 0, 'permanent': sum(t[k] for k in life.PERMANENT) > 0,
        **{kind: t[k] > 0 for k, (kind, _) in life.CURSES.items()},
    }


def defenses(rows):
    t = dict(zip(NAMES, rows.T, strict=True))
    cd1, cd2, cd3 = (t[name] for name in COOLDOWNS)
    return {
        **base_defenses(t, 1200., VIGOR),
        'weak': t[WEAK] > 0, 'regen': t[REGEN] > 0, 'steady': t[STEADY],
        'rally': 1.25 ** (t[VAMP[1]] > 0) * 1.35 ** (t[VAMP[2]] > 0),
        'cooldown': 12. * .95 ** cd1 * .925 ** cd2 * .90 ** cd3,
    }


class Hit(NamedTuple):
    time: float
    physical: float
    cover: int = 0  # 1: 反击中；2: 冷却结束才可反击；-1: 抓取；0: 无保护
    launch: bool = False
    elemental: float = 0.
    school: str = ''
    source: int = 0


def _window(a, hit, index, window):
    # Up to one timed source is legal. A flask/roll tests only the exposed first hit.
    if not window:
        return False, False
    return a['chain'] & (hit.time < 15.), (a['flask'] | a['roll']) & (index == 0)


def sequence(a, start, hits, *, contact=(), window=False, scorpion=False, physical=.76,
             scale=1., rally=0., church=False, revived=False, injury=1., procs=0, trace=False):
    """One proc history. A tuple indicates start as a % of max HP; scalar means HP.

    All arrays are indexed by defense state. An optional leading axis represents
    independent test intensities. Protection and low health are checked per hit.
    """
    maximum = a['full']
    if church:
        maximum = maximum * np.where(a['church'], 1.05, 1.)
    if revived:
        maximum = maximum * .75 ** a['revived']
    hp = maximum * (start[0] / 100) if isinstance(start, tuple) else np.minimum(maximum, float(start))
    threshold = .40 * maximum
    regen_start = np.where((hp < threshold - EPS) & a['regen'], 0., np.inf)
    last_launch = -np.inf
    previous = lost = 0.
    history = []
    base = physical * a['物理'] * (1.03 if scorpion else 1.)
    low = .84 ** a['low']
    for i, hit in enumerate(hits):
        now = hit.time
        if i:
            alive = hp > EPS
            if now >= 1.:
                ticks = (np.maximum(0., np.floor(now - regen_start)) -
                         np.maximum(0., np.floor(previous - regen_start)))
                hp = hp + alive * (ticks * (.005 * maximum + 1.) +
                                   2 * a['steady'] * (int(now) - int(previous)))
            # Only a separate, successful post-action weapon hit can rally.
            if rally and now - previous <= 4. and not (hits[i-1].cover == hit.cover == 1):
                hp = hp + alive * np.minimum(lost, rally * a['rally'])
            hp = np.minimum(hp, maximum)
        damage = base * hit.physical
        if hit.elemental:
            damage = damage + hit.elemental * ELEMENT[hit.school] * a[hit.school]
        damage = damage * scale
        repeated, brief = _window(a, hit, i, window)
        if window:
            damage = damage * np.where(repeated, 1.35, np.where(brief, 1.45, 1.))
        if hit.source == 0 and any(0 < now - t < 13. for t in contact):
            damage = damage * np.where(a['weak'], .87, 1.)
        if i:
            damage = damage * injury * np.where(a['knock'] & (now - last_launch < 20.), .80, 1.)
        protected = (a['cooldown'] + 1.5 <= now) if hit.cover == 2 else hit.cover == 1
        if hit.cover > 0:
            damage = damage * np.where(protected, .25, 1.)
        damage = damage * np.where(hp < threshold - EPS, low, 1.)
        # procs contains only eligible draws, one per incoming attack, not per source.
        null = a['red'] & (a['permanent'] | scorpion | repeated | brief) & bool(procs & (1 << i))
        if procs:
            damage = np.where(null, np.minimum(1., damage), damage)
        remaining = hp - damage
        if hit.cover > 0:
            remaining = np.where(protected, np.maximum(remaining, np.minimum(hp, 1.)), remaining)
        remaining = np.where(remaining > EPS, remaining, 0.)
        if hit.launch:
            last_launch = np.where(null, last_launch, now)
        regen_start = np.where((remaining < threshold - EPS) & a['regen'],
                               np.minimum(regen_start, now), regen_start)
        previous, lost, hp = now, hp - remaining, remaining
        if trace:
            history.append(hp)
    return np.stack(history) if trace else hp


# The conditional event simulator is separate from the guaranteed thresholds.
PROC = .20


def survival(a, start, hits, *, scorpion=False, window=False, **settings):
    """Enumerate the joint proc histories; an earlier proc can make later hits lethal."""
    options = dict(scorpion=scorpion, window=window, **settings)
    baseline = (sequence(a, start, hits, **options) > EPS).astype(float)
    draws = []
    eligible = np.zeros(len(a['red']), dtype=bool)
    for i, hit in enumerate(hits):
        repeated, brief = _window(a, hit, i, window)
        mask = a['red'] & (a['permanent'] | scorpion | repeated | brief)
        if mask.any():
            draws.append(1 << i)
            eligible |= mask
    if not draws:
        return baseline
    # A masked draw on an ineligible hit is a no-op in sequence(). Its two
    # probabilities add to one, also when candidates have different windows.
    subset = {k: v[eligible] for k, v in a.items()}
    baseline[..., eligible] *= (1. - PROC) ** len(draws)
    for bits in range(1, 1 << len(draws)):
        procs = sum(bit for j, bit in enumerate(draws) if bits & (1 << j))
        weight = PROC ** bits.bit_count() * (1. - PROC) ** (len(draws) - bits.bit_count())
        end = sequence(subset, start, hits, procs=procs, **options)
        baseline[..., eligible] += weight * (end > EPS)
    return baseline


def _denominators(states, hits):
    """Reciprocal thresholds per unit of remaining HP, excluding fixed defences.

    First and second multipliers are a and b. Above the low-HP line, the
    second hit is still unmitigated at the first lethal point iff
    r*b >= .4*(a+b). Test the exact breakpoints in integer percent. Below
    40% both hits are reduced. No healing, dodge or red proc is guaranteed.
    """
    low, knock, revived, roll, chain, flask, weak = states.astype(np.int32).T
    low_factor = .84 ** low
    # The common remaining fraction cancels within each band. 20 represents
    # all positive values below 40%; 80/90/98 are the reachable breakpoints
    # for equal hits, a launch on hit one, and first-hit exposure respectively.
    bands = (20, 40, 80, 90, 98)
    # Launch: absent, both hits, or only after the first. One timed vulnerability
    # at most; model both absent and exposed, without assigning probabilities.
    # Only a still-weakened attacker gets this factor. The unweakened
    # branch includes misses, expiry, other enemies and non-Raider heroes.
    contact = (0, 1) if weak.any() else (0,)
    for launch, after_revive, dodge, repeated, drink, affected in product(
            range(hits + 1), (0, 1), (0, 1), (0, 1), (0, 1), contact):
        a = (100 - 20 * knock * (launch == 1)) * (100 + 45 * (roll * dodge + flask * drink))
        b = (100 - 20 * knock * (launch != 0)) * 100
        common = (1.35 ** (chain * repeated)) / (.75 ** (revived * after_revive)) / 10000
        common *= np.where(weak & affected, .87, 1.)
        if hits == 1:
            yield common * a * low_factor
            yield common * a
            continue
        for hp in bands:
            if hp < 40:
                yield common * (a + b) * low_factor
            else:
                yield common * (a + np.where(hp * b >= 40 * (a + b), b, b * low_factor))


def pursuit_ratios(info, check):
    """Compare post-action thresholds against a common feasible field.

    Group identical conditional states first. For a given damage type, if z
    is full HP divided by permanent damage taken and d is the denominator,
    the worst matched ratio is z / max_event(d * max_other(z_other/d_other)).
    This avoids a dense candidate-by-scenario table.
    """
    z = np.column_stack([info['full'] / info[k] for k in life.ELEMENTS])
    columns = ('low', 'knock', 'revived', 'roll', 'chain', 'flask')
    weak = info.get('weak', np.zeros(len(z), dtype=bool))
    state = np.column_stack([*(info[k] for k in columns), weak])
    states, group = np.unique(state, axis=0, return_inverse=True)
    group = group.ravel()
    highest = np.zeros((len(states), z.shape[1]))
    np.maximum.at(highest, group, z)
    ratios = []
    for hits in (1, 2):
        required = np.zeros_like(highest)
        for i, d in enumerate(_denominators(states, hits)):
            if not i % 32:
                check()
            peak = (highest / d[:, None]).max(axis=0)
            np.maximum(required, d[:, None] * peak, out=required)
        ratios.append((z / required[group]).min(axis=1))
    # Cancel floating-point differences between algebraically equal profiles.
    return np.sort(np.round(np.column_stack(ratios), 12), axis=1)
