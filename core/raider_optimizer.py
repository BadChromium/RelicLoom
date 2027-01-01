"""无赖专用的一键推荐。与通用 MILP 共用库存、分级和硬条件，不重排输出榜。"""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from itertools import chain, product
import math
from pathlib import Path
from time import monotonic

import numpy as np

from core import loadout_survival as life, raider_cycle as cycle
from core.loadout_goals import ALIASES, normalize_goal
from core.loadout_optimizer import COLORS, VAMP, _initial_kind, _is_repeatable, _score_map
from core.official_relics import identify_official_relic
from core.relic_scoring import normalize_scoring
from core.utils import get_resource_path

FIST = '通过潜在能力，能比较容易找到拳头'
KILL = '打倒敌人时，能累积绝招量表'
_RALLY = 2
STYLES = {'R07_guard': '减伤', 'R07': '拳套减伤'}


class Rules:
    """Match ANDs of ORs, consuming one occurrence per positive group.

    Keys are strings for effects and integers for official relics. A covered
    initial replacement does not satisfy a positive requirement. An exclusion
    forbids its physical presence, just like the manual optimizer.
    """
    def __init__(self, groups):
        self.positive, self.exclude = [], set()
        if not isinstance(groups, list):
            raise ValueError('必备条件格式无效')
        for group in groups:
            if not isinstance(group, list) or not group:
                raise ValueError('必备条件组不能为空')
            keys, signs = set(), set()
            for entry in group:
                if not isinstance(entry, dict) or type(entry.get('exclude', False)) is not bool:
                    raise ValueError('必备条件条目无效')
                signs.add(entry.get('exclude', False))
                key = entry.get('name')
                if entry.get('kind') == 'affix' and isinstance(key, str) and key.strip():
                    keys.add(ALIASES.get(key, key))
                elif entry.get('kind') == 'official' and type(entry.get('id')) is int:
                    keys.add(entry['id'])
                else:
                    raise ValueError('必备词条或官方遗物编号无效')
            if len(signs) != 1:
                raise ValueError('同一条件组不能混合正向和反向条件')
            if True in signs:
                self.exclude.update(keys)
            else:
                self.positive.append(keys)
        self.keys = set().union(*self.positive)
        self.kinds = {_initial_kind(k) for k in self.keys if isinstance(k, str)} - {None}

    def signature(self, item):
        if not self.keys:
            return ()
        found = []
        if item['relic_type'] == 'normal' and item.get('official_id') in self.keys:
            found.append((None, item['official_id']))
        for name in item['affixes']:
            kind = _initial_kind(name)
            if name in self.keys or kind in self.kinds:
                found.append((kind, name if name in self.keys else None))
        return tuple(found)

    def matches(self, signatures):
        if not self.positive:
            return True
        active, available = set(), []
        for kind, key in chain.from_iterable(signatures):
            if kind is not None:
                if kind in active:
                    continue
                active.add(kind)
            if key is not None:
                available.append(key)
        if len(available) < len(self.positive):
            return False
        owners = {}

        def assign(i, visited):
            for slot, key in enumerate(available):
                if slot in visited or key not in self.positive[i]:
                    continue
                visited.add(slot)
                if slot not in owners or assign(owners[slot], visited):
                    owners[slot] = i
                    return True
            return False

        return all(assign(i, set()) for i in range(len(self.positive)))


class Grades:
    """Use saved S–E preferences only after survival. No red/curse bonus."""
    def __init__(self, presets, scoring, fist, *, base=None):
        from core.loadout_metrics import effect

        scores = normalize_scoring(scoring)
        base = base or ('build_R07_' if fist else 'build_R07_guard_')
        self.raider = base in ('build_R07_', 'build_R07_guard_')
        self.maps, self.negative = {}, {}
        for mode, records in [('normal', presets.normal_dedicated),
                              ('deepnight', presets.deepnight_whitelist_dedicated)]:
            local = records.get(base + mode)
            if not local or not local.get('is_active', True):
                raise ValueError('普通和深夜流派须同时存在并启用，请检查配装预设。')
            general = getattr(presets, mode + '_general') or {}
            self.maps[mode] = _score_map(local, general, scores, mode)
            if mode == 'normal':
                self.official = {**general.get('official_scores', {}), **local.get('official_scores', {})}
            else:
                self.negative = {**scores['negative_tiers'], **general.get('negative_tiers', {}),
                                 **local.get('negative_tiers', {})}
                weights = {**scores[mode]['negative'], **scores[mode]['positive']}
                self.maps[mode].update({k: weights[v] for k, v in self.negative.items()})
        names = ['提升物理攻击力' + s for s in ('', '+1', '+2', '+3', '+4')]
        names.append('提升近战攻击力')
        if fist:
            names.append('提升拳头的攻击力')
        self.output = {k: 1. + effect(k)[1] for k in names}

    def risky(self, item):
        # Unmodelled status buildup and E grades are not permanent bans.
        if item['relic_type'] != 'deepnight':
            return False
        return any(self.negative.get(n) == 'unacceptable' or n == '持续减少血量' or
                   (n.endswith('量表') and n.startswith(('血量没有全满时，累积', '受到损伤时，会累积')))
                   for n in item['affixes'])

    def terms(self, item):
        mode = item['relic_type']
        scores = self.maps[mode]
        names = item['affixes']
        fixed, factors = 0, 1.
        initial, credits = {}, {}
        target = self.official.get(str(item.get('official_id'))) if mode == 'normal' else None
        if target is not None:
            fixed = target - sum(scores.get(k, 0) for k in set(names))
        # Subtract the original component above even for a whole-item override,
        # but don't add its kill-to-Art credit back in either Raider style.
        for name in names:
            if self.raider and name in (KILL, KILL + '+1'):
                continue
            points = scores.get(name, 0)
            factors *= self.output.get(name, 1.)
            kind = _initial_kind(name)
            if kind:
                initial.setdefault(kind, points)
            elif _is_repeatable(mode, name) or points < 0 or (mode == 'deepnight' and name in self.negative):
                fixed += points
            elif points or name in VAMP:
                group = ('三把武器' if name.startswith('装备三把以上类别为') and
                         name.endswith('能提升攻击力') else name)
                credits[group] = max(points, credits.get(group, 0))
        return fixed, tuple(sorted(credits.items())), tuple(sorted(initial.items())), factors

    @staticmethod
    def total(terms):
        once, initial = {}, {}
        score, output = 0, 1.
        for fixed, credits, starts, factor in terms:
            score += fixed
            output *= factor
            for key, points in credits:
                once[key] = max(once.get(key, 0), points)
            for key, points in starts:
                initial.setdefault(key, points)
        if VAMP[1] in once or VAMP[2] in once:
            once.pop(VAMP[0], None)
        return score + sum(once.values()) + sum(initial.values()), round(output, 10)

    def score(self, gear):
        return self.total(map(self.terms, gear))


def _curse_ok(number, red, policy):
    # The checkbox never sets "force". An explicitly saved stricter rule still applies.
    ok = number <= 1
    if policy == 'force':
        return ok & red & (number == 1)
    if policy == 'paired':
        return ok & ((number == 0) | red)
    if policy == 'ban':
        return number == 0
    return ok


def hard_mask(rows, cfg, *, hero='无赖', names=cycle.NAMES):
    """Apply only the saved manual safety cuts, independently of pursuit ranking."""
    safety = life.Survival(cfg, hero)
    t = dict(zip(names, rows.T, strict=True))
    red = t[life.RED] > 0
    valid = _curse_ok(sum(t[k] for k in life.CURSES), red, cfg['curse_policy'])
    if cfg['ko_max'] == 100 and not cfg['stable_min']:
        return valid
    flat = np.full(len(rows), float(cfg['base_hp']))
    mult, common = np.ones(len(rows)), np.ones(len(rows))
    phys = np.full(len(rows), float(safety.external[0]))
    element = np.full(len(rows), float(safety.external[safety.index]))
    for name, n in t.items():
        deep = name == cycle.DEEP_HP
        term = safety.term('deepnight' if deep else 'normal', life.HP if deep else name)
        if not term or not n.any():
            continue
        power = n > 0 if term.unique else n
        flat += term.flat * power
        mult *= term.hp ** power
        common *= (term.common * term.window) ** power
        phys *= term.rates[0] ** power
        element *= term.rates[safety.index] ** power
    hp = flat * mult
    current = hp * cfg['current_hp'] / 100
    mixed = safety.phys * phys + (1 - safety.phys) * element
    trigger = (cfg['external'] != 'none') | (sum(t[n] for n in (*life.PERMANENT, *safety.active)) > 0)
    lethal = cfg['hit'] * mixed * common >= current - 1e-9
    ko = np.where(lethal, 100 - cfg['proc_rate'] * (red & trigger), 0)
    return (valid & (current > cfg['residual']) & (hp / mixed >= cfg['stable_min'] - cycle.EPS)
            & (ko <= cfg['ko_max']))


_SLOT = {**COLORS, 'White (any colour)': '*'}
_MAX_SHAPES = 1_500_000
_MAX_PAIRS = 1_200_000
_INCOMPLETE = '组合规模超过一键推荐的资源上限，未完成搜索。请增加必备条件后重试。'


def _slots(vessel, deep):
    colors = tuple(_SLOT.get(part.strip()) for part in vessel['deep_en' if deep else 'normal_en'].split(','))
    if len(colors) != 3 or not all(colors):
        raise ValueError('器皿槽色不完整或无法识别：' + vessel['name_en'])
    return colors


def _inventory(relics):
    result, ids = [], set()
    for item in relics:
        if item.get('relic_type') not in ('normal', 'deepnight') or item.get('color') not in COLORS.values():
            continue
        key, names = item.get('id'), item.get('affixes')
        if (type(key) is not int or key in ids or not isinstance(names, (tuple, list)) or
                not 1 <= len(names) <= 6 or not all(isinstance(n, str) and n.strip() for n in names)):
            raise ValueError('库存实例编号冲突或词条格式不完整，请刷新库存。')
        if item.get('official_id') is not None and type(item['official_id']) is not int:
            raise ValueError('官方遗物编号格式错误，请刷新库存。')
        ids.add(key)
        row = dict(item, affixes=[ALIASES.get(n, n) for n in names])
        row['official_id'] = identify_official_relic(row) if row['relic_type'] == 'normal' else None
        if row['official_id'] == cycle.RED_ID and not cycle.is_red(row):
            row['official_id'] = None
        result.append(row)
    return sorted(result, key=lambda r: r['id'])


def _pool(item):
    return next((1 if n == FIST else 2 for n in item['affixes'] if _initial_kind(n) == '武器池'), 0)


class _Triples:
    """Triples with the same legality signature. Retain every ordered physical expansion."""
    def __init__(self, variants, index):
        self.patterns = list(variants.values())
        self.rows = cycle.count_rows(variants.keys(), index)


# Recovery, cooldown and rally grades matter when expanding physical ties,
# not as guaranteed HP before the next hit. Keep red and church for saved cuts.
_NAMES = tuple(n for n in cycle.NAMES if n not in (
    cycle.REGEN, cycle.STEADY, *cycle.COOLDOWNS, *VAMP))
_INDEX = {key: i for i, key in enumerate(_NAMES)}


def _defenses(rows):
    t = dict(zip(_NAMES, rows.T, strict=True))
    return {**cycle.base_defenses(t, 1200., cycle.VIGOR), 'weak': t[cycle.WEAK] > 0}


class _Inventory:
    index = _INDEX
    side = _Triples

    @staticmethod
    def roles(item):
        names = item['affixes']
        return _RALLY if any(v in names for v in VAMP) else 0

    def __init__(self, items, rules, check):
        groups = defaultdict(list)
        for item in items:
            names = item['affixes']
            roles = self.roles(item)
            weak = sum(n in life.CURSES for n in names)
            if weak > 1:
                continue
            key = (item['relic_type'] == 'deepnight', item['color'], _pool(item), roles,
                   weak, cycle.is_red(item), rules.signature(item), tuple(sorted(cycle.tokens(item, self.index))))
            groups[key].append(item)
        self.keys = list(groups)
        self.items = list(groups.values())
        self.check = check
        self.cache = {}
        self.size = 0

    def halves(self, deep, slots):
        if (deep, slots) in self.cache:
            return self.cache[deep, slots]
        choices = [[i for i, key in enumerate(self.keys) if key[0] == deep and slot in ('*', key[1])]
                   for slot in slots]
        variants = defaultdict(lambda: defaultdict(list))
        counts = list(map(len, self.items))
        for i, (x, y, z) in enumerate(product(*choices)):
            if not i % 4096:
                self.check()
            if ((x == y or x == z) and counts[x] < 2 or y == z and counts[y] < 2 or
                    x == y == z and counts[x] < 3):
                continue
            a, b, c = self.keys[x], self.keys[y], self.keys[z]
            curses = a[4] + b[4] + c[4]
            if curses > 1:
                continue
            key = (a[2] or b[2] or c[2], a[3] | b[3] | c[3], curses,
                   a[5] or b[5] or c[5], a[6] + b[6] + c[6])
            tokens = tuple(sorted(a[7] + b[7] + c[7]))
            variants[key][tokens].append((x, y, z))
            self.size += 1
            if self.size > _MAX_SHAPES:
                raise TimeoutError(_INCOMPLETE)
        result = []
        for i, (key, block) in enumerate(variants.items()):
            if not i % 128:
                self.check()
            result.append((key, self.side(block, self.index)))
        self.cache[deep, slots] = result
        return result


class _PursuitPool:
    """Keep the physical expansion map across ties and optional priority tiers."""
    hero = '无赖'
    names = _NAMES
    defenses = staticmethod(_defenses)

    def __init__(self, cfg):
        self.cfg = cfg
        self.blocks = []
        self.best = None

    def priority(self, roles):
        # Raider already separates soft safety and neutral weapon-pool tiers.
        return False, (0, True)

    def _eligible(self, left, right, check):
        total = len(left.rows) * len(right.rows)
        for start in range(0, total, 65536):
            check()
            ids = np.arange(start, min(start + 65536, total), dtype=np.int64)
            if self.cfg['ko_max'] < 100 or self.cfg['stable_min']:
                x, y = divmod(ids, len(right.rows))
                valid = hard_mask(left.rows[x] + right.rows[y], self.cfg,
                                  hero=self.hero, names=self.names)
                ids = ids[valid]
            if len(ids):
                yield ids

    def add(self, index, left, right, roles, check):
        risk, tier = self.priority(roles)
        self.blocks.append((index, left, right, risk, tier))
        # A role mask is not a feasible tier until at least one pair also
        # meets the saved survival cuts. No arrays retained for this probe.
        if tier is not None and (self.best is None or tier > self.best):
            if next(self._eligible(left, right, check), None) is not None:
                self.best = tier

    def _profiles(self, check):
        # The same defensive triple fits multiple vessels and role masks.
        # Intern only its numerical features, never the ordered inventory
        # patterns, hook tier or saved constraints needed for reconstruction.
        halves, refs = {}, {}

        def codes(side):
            if side not in refs:
                keys = side.rows.astype(np.int8)
                refs[side] = np.fromiter((halves.setdefault(k.tobytes(), len(halves)) for k in keys),
                                         dtype=np.int64, count=len(keys))
            return refs[side]

        clean = self.best[1]
        parts, blocks = [], []
        count = 0
        for cup, left, right, risk, tier in self.blocks:
            if clean and risk:
                continue
            for ids in self._eligible(left, right, check):
                count += len(ids)
                # Separate the budget for compact links from the budget for
                # distinct comparisons. Neither limit permits a partial result.
                if count > 4 * _MAX_PAIRS:
                    raise TimeoutError(_INCOMPLETE)
                x, y = divmod(ids, len(right.rows))
                # One half contains at most _MAX_SHAPES triples (< 2**31).
                parts.append((codes(left)[x] << 32) | codes(right)[y])
                blocks.append((cup, left, right, ids, tier))
        links, back = np.unique(np.concatenate(parts), return_inverse=True)
        del parts
        check()
        if len(links) > _MAX_PAIRS:
            raise TimeoutError(_INCOMPLETE)
        features = np.frombuffer(b''.join(halves), dtype=np.int8).reshape(-1, len(self.names))
        # Six cards with at most six lines each fit safely in signed bytes.
        combined = features[links >> 32] + features[links & 0xffffffff]
        keys, groups = np.unique(combined.view('V' + str(len(self.names))).ravel(), return_inverse=True)
        inverse = groups.ravel()[back.ravel()]
        return blocks, keys, inverse

    def rank(self, check):
        blocks, keys, inverse = self._profiles(check)
        rows = keys.view(np.int8).reshape(-1, len(self.names)).astype(np.int16)
        check()
        ratios = cycle.pursuit_ratios(self.defenses(rows), check)
        offset = 0
        possible = np.zeros(len(rows), dtype=bool)
        for _, _, _, ids, tier in blocks:
            if tier == self.best:
                possible[inverse[offset:offset + len(ids)]] = True
            offset += len(ids)
        for column in ratios.T:
            possible &= column == column[possible].max()
        offset = 0
        for cup, left, right, ids, tier in blocks:
            check()
            indices = inverse[offset:offset + len(ids)]
            offset += len(ids)
            if tier != self.best:
                continue
            for j in np.flatnonzero(possible[indices]):
                x, y = divmod(ids[j], len(right.rows))
                yield (cup, ratios[indices[j]].tolist()), left.patterns[x], right.patterns[y]


def _legal_blocks(inventory, cups, rules, cfg, fist, required, check, *, required_roles):
    """Compare both ordered halves before accepting a weapon pool or role mask."""
    for index, (_, normal, deep) in enumerate(cups):
        check()
        first = inventory.halves(False, normal)
        if required:
            first = [(tag, side) for tag, side in first if tag[3]]
        if not first:
            continue
        second = inventory.halves(True, deep)
        for i, (a, b) in enumerate(product(first, second)):
            if not i % 4096:
                check()
            (p, roles, n, red, sig), left = a
            (q, more, m, _, sig2), right = b
            if (roles | more) & required_roles != required_roles or (fist and (p or q) != 1):
                continue
            if not _curse_ok(n + m, red, cfg['curse_policy']) or not rules.matches((sig, sig2)):
                continue
            yield index, left, right, roles | more


def _join(inventory, cups, rules, cfg, fist, required, check):
    pool = _PursuitPool(cfg)
    for block in _legal_blocks(inventory, cups, rules, cfg, fist, required,
                               check, required_roles=_RALLY):
        pool.add(*block, check)
    return pool


def _expand(pool, inventory, grades, check):
    """Exact tie-breaks on physical instances without expanding the entire warehouse."""
    @lru_cache(None)
    def choices(group):
        variants, result = defaultdict(int), []
        for item in inventory.items[group]:
            terms = grades.terms(item)
            # A group has one mode, so at most three simultaneous uses. Among
            # identical scoring profiles those three smallest IDs always suffice.
            if variants[terms] == 3:
                continue
            variants[terms] += 1
            limit = terms[0] + sum(max(0, p) for _, p in terms[1] + terms[2])
            result.append((limit, terms, item))
        result.sort(key=lambda row: (-row[0], -row[1][3], row[2]['id']))
        # A credit guaranteed by every variant of a slot cannot be scored in
        # full again by another slot. Keep first-wins and once-only keys apart.
        common = None
        for _, terms, _ in result:
            positive = {(kind, k): p for kind in (1, 2) for k, p in terms[kind] if p > 0}
            common = (positive if common is None else
                      {k: min(p, positive[k]) for k, p in common.items() if k in positive})
            if not common:
                break
        return result, common, max(row[1][3] for row in result)

    best = answer = None
    steps = 0
    chosen, costs, used = [], [], set()

    def visit(i, groups, remaining, record, estimate, output):
        nonlocal best, answer, steps
        if i == 6:
            points, output = grades.total(costs)
            key = (-points, -output, order, tuple(item['id'] for item in chosen))
            if best is None or key < best:
                best, answer = key, (record, list(chosen), points, output)
            return
        for bound, terms, item in groups[i][0]:
            steps += 1
            if not steps % 4096:
                check()
            limit = estimate + bound + remaining[i+1]
            if best and limit < -best[0]:
                break
            if item['id'] in used:
                continue
            factor = output * terms[3]
            if best and limit == -best[0]:
                # Multiply in the same order as total(), then apply its rounding.
                upper = round(math.prod((g[2] for g in groups[i+1:]), start=factor), 10)
                prefix = tuple(r['id'] for r in chosen) + (item['id'],)
                if (-upper, order, prefix) > (best[1], best[2], best[3][:i+1]):
                    continue
            chosen.append(item)
            costs.append(terms)
            used.add(item['id'])
            visit(i+1, groups, remaining, record, estimate + bound, factor)
            used.remove(item['id'])
            costs.pop()
            chosen.pop()

    for record, first, second in pool.rank(check):
        for step, (left, right) in enumerate(product(first, second)):
            if not step % 4096:
                check()
            pattern = left + right
            # Only after survival, grade and output tie: avoid wasted pool
            # replacements and put the effective one as far left as possible.
            slots = [i for i, g in enumerate(pattern) if inventory.keys[g][2]] if grades.raider else []
            order = (len(slots), slots[0] if slots else 0, record[0])
            groups = [choices(g) for g in pattern]
            remaining = [0] * 7
            discount, seen = 0, {}
            for i in reversed(range(6)):
                options, common, _ = groups[i]
                remaining[i] = remaining[i+1] + options[0][0]
                for k, p in common.items():
                    # sum(min credits) - max(min credits) is a lower bound
                    # on double-counting, even for a weaker first replacement.
                    prior = seen.get(k, 0)
                    discount += min(p, prior)
                    seen[k] = max(p, prior)
            visit(0, groups, remaining, record, -discount, 1.)
    if answer is None:
        raise RuntimeError('未能还原六件不同的库存实例，请刷新后重试。')
    return answer


def _annotate(gear):
    first, annotated = {}, []
    for item in gear:
        status = {}
        for name in item['affixes']:
            kind = _initial_kind(name)
            if kind:
                status[name] = '被左侧覆盖，不计分' if kind in first else '生效'
                first.setdefault(kind, name)
        annotated.append(dict(item, initial_effect_status=status))
    return first.get('武器池'), annotated


def _downsides(gear):
    native = Path(get_resource_path('data/deepnight_neg.txt')).read_text(encoding='utf-8-sig')
    penalties = {name.strip() for name in native.splitlines()} | set(life.PERMANENT)
    downsides = Counter(k for item in gear[3:] for k in item['affixes'] if k in penalties)
    return dict(downsides)


def _result(answer, cups, grades, fist, require_red, cfg, rules):
    (index, ratios), gear, points, output = answer
    cup, normal, deep = cups[index]
    info = cycle.defenses(cycle.counts([gear]))
    active, annotated = _annotate(gear)
    risk = life.Survival(cfg, '无赖')
    names = [n for r in gear for n in r['affixes']]
    required = require_red or cfg['curse_policy'] == 'force'
    # Recheck the expanded six pieces, including the scalar saved safety cuts.
    if (len(gear) != 6 or len({r['id'] for r in gear}) != 6 or (required and not info['red'][0]) or
            not any(n in VAMP for n in names) or sum(n in life.CURSES for n in names) > 1 or
            any((r['relic_type'] == 'deepnight') != (i >= 3) for i, r in enumerate(gear)) or
            (fist and active != FIST) or not rules.matches(map(rules.signature, gear)) or
            not risk.permits(risk.evaluate(gear)) or
            any(slot not in ('*', r['color']) for slot, r in zip(normal + deep, gear))):
        raise RuntimeError('库存实例与硬条件复核不一致，已停止推荐。')
    warnings = []
    if not fist and active:
        warnings.append('无法在当前条件下保留原武器池。实际生效：' + active + '。')
    if any(grades.risky(item) for item in gear):
        warnings.append('当前条件下需要使用含 E 级或未量化持续损耗、异常累积的遗物，请核对负面词条。')
    downsides = _downsides(gear)
    return dict(status='transition' if warnings else 'ready', warnings=warnings, fist=fist,
                downsides=downsides, require_red=require_red, vessel=cup['name_en'], vessel_name=cup.get('name', cup['name_en']),
                obtain=cup.get('obtain_en', ''), slot_colors=list(normal + deep), relics=annotated,
                ratios=ratios, rally=float(info['rally'][0]), score=points, output=output,
                full=float(info['full'][0]), cooldown=float(info['cooldown'][0]), low=int(info['low'][0]),
                red=bool(info['red'][0]), weak=bool(info['weak'][0]), knock=bool(info['knock'][0]),
                pool=active, manual_groups=len(rules.positive), exclusions=len(rules.exclude),
                policy=cfg['curse_policy'], stable_min=cfg['stable_min'], ko_max=cfg['ko_max'])


def recommend(relics, vessels, presets, scoring_config, *, fist=False, require_red=False,
              required_groups=None, goal=None, cancelled=None, progress=None, time_limit=60):
    """One snapshot in, at most one ordered loadout out. No writes, no game access."""
    deadline = monotonic() + time_limit

    def check():
        if cancelled and cancelled():
            raise InterruptedError('已取消一键推荐。')
        if monotonic() >= deadline:
            raise TimeoutError('搜索超时，尚未完成所有器皿的比较，请缩小范围后重试。')

    def fail(reason, status='infeasible'):
        return {'status': status, 'message': reason}

    check()
    cfg = normalize_goal(goal)
    if cfg['beast_claw']:
        raise ValueError('无赖不能使用复仇者的必带兽爪条件。')
    rules = Rules([] if required_groups is None else required_groups)
    grades = Grades(presets, scoring_config, fist)
    items = _inventory(relics)
    required = require_red or cfg['curse_policy'] == 'force'
    if required and not any(cycle.is_red(r) for r in items):
        return fail('当前库存没有红安定「安定的遗志」。蓝色「安定者的遗志」不能替代。', 'missing_red')
    items = [r for r in items if r.get('official_id') not in rules.exclude and
             rules.exclude.isdisjoint(r['affixes'])]
    if required and not any(cycle.is_red(r) for r in items):
        return fail('反向条件排除了必带的红安定，请检查该流派的必备条件。')
    if any(sum(item['relic_type'] == k for item in items) < 3 for k in ('normal', 'deepnight')):
        return fail('过滤后普通和深夜遗物各需至少 3 件。请检查库存及反向条件。')
    names = {n for item in items for n in item['affixes']}
    missing = []
    if not names.intersection(VAMP):
        missing.append('受伤后攻击恢复血量（虚血）')
    if fist and FIST not in names:
        missing.append('拳头改池')
    if missing:
        return fail('当前库存或条件下缺少：' + '、'.join(missing) + '。')
    cups = [(v, _slots(v, False), _slots(v, True)) for v in vessels
            if v['hero_en'] in ('Raider', 'Any Nightfarer') and v.get('unlocked', True)]
    if not cups:
        return fail('当前没有可用的无赖或通用器皿。')
    # Preserve the weapon pool and avoid unpriced hazards when feasible. These
    # are preference tiers, never exceptions to identity or manual hard rules.
    seen = set()
    for allow_risk, allow_pool in product((False, True), repeat=2):
        check()
        eligible = [r for r in items if (allow_risk or not grades.risky(r)) and
                    (fist or allow_pool or not _pool(r))]
        key = tuple(r['id'] for r in eligible)
        if key in seen:
            continue
        seen.add(key)
        if progress:
            progress(f'正在比较 {len(cups)} 个器皿的槽色、顺序和必备条件…')
        inventory = _Inventory(eligible, rules, check)
        pool = _join(inventory, cups, rules, cfg, fist, required, check)
        if pool.best is not None:
            if progress:
                progress('正在比较收招后的一击和连续两击，核对偏低减、弹飞减和命中降攻…')
            answer = _expand(pool, inventory, grades, check)
            check()
            return _result(answer, cups, grades, fist, require_red, cfg, rules)
    check()
    red = '必带红安定、' if required else ''
    return fail('无法同时满足' + red + '器皿槽色、流派身份、必备条件、至多一条易伤及已存安全线。未放宽任何硬条件。')
