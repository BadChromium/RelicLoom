"""Bounded meet-in-the-middle accelerator for long K-best searches.

The first solution and the damage ceiling always use the original MILP. For
later places, join two lists of colour-compatible triples lazily in decreasing
(optimistic points, optimistic damage) order. Keep a result only after solving
that SAME model with the selected IDs fixed. The next verified set is final
when it dominates all remaining bounds. If the bounds are too loose or the
lists too big, discard the cache and return to unrestricted MILP + no-goods.
"""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import count, product

from core.loadout_optimizer import VAMP, _initial_kind, _slots
from core.loadout_survival import CURSES, PERMANENT, RED


class UseMILP(Exception):
    """The bounded cache is not economical for this cup. No result is lost."""


def _risk_keys(items, survival):
    # Identical multisets in each mode give identical risk and conditional
    # credit. Keep multiplicities (including same-name curses), not just flags.
    cfg = survival.cfg
    safety = cfg['ko_max'] < 100 or cfg['stable_min']
    if not safety and cfg['curse_policy'] == 'free':
        return None
    # Use only the selected damage types, not the unused resistance columns.
    # Unique bonuses keep their identity, including effects in both modes.
    def key(mode, name):
        trigger = name if name in CURSES or name in PERMANENT or name == RED else ''
        t = survival.term(mode, name) if safety else None
        if t and (t.flat or t.hp != 1 or t.common != 1 or t.window != 1
                  or t.rates[0] != 1 or t.rates[survival.index] != 1):
            return (trigger, name if t.unique else '', t.flat, t.hp, t.common, t.window,
                    t.rates[0], t.rates[survival.index])
        if trigger:
            return (trigger,)
        return None

    return [tuple(k for n in item['affixes'] if (k := key(item['relic_type'], n))) for item in items]


def _credit_bound(ids, direct, credits):
    # Mirror only unconditional conflicts. The best activation of a skill
    # is optimistic even if a different replacement wins in equip order.
    # Same-name tiers in the two modes may have different point values.
    best, fixed = {}, 0
    for h in ids:
        fixed += direct[h]
        for key, points in credits[h]:
            if points > best.get(key, 0):
                best[key] = points
    if VAMP[0] in best:
        # Base recovery conflicts with both enhanced values, but the
        # current MILP does not make +1 and +2 mutually exclusive.
        fixed += max(best.pop(VAMP[0]), sum(best.pop(k, 0) for k in VAMP[1:]))
    return fixed + sum(best.values())


def _triples(choices, prior, direct, credits, check, partner, floor, relaxed, risk_keys):
    # The third item plus the opposite side has a bound conditional on
    # the flags of the first two items. Stop as soon as that bound fails.
    first, second, last = sorted(choices, key=len)
    if len(first) * len(second) > 150_000:
        raise UseMILP
    third = {mask: sorted(((z * partner[mask | c], z, k, c) for z, k, c in last),
                          reverse=True) for mask in partner}
    seen, groups = set(), defaultdict(list)
    for step, ((x, i, a), (y, j, b)) in enumerate(product(first, second)):
        if not step % 256:
            check()
        if i == j:
            continue
        for gain, z, k, c in third[a | b]:
            if x * y * gain < floor - 1e-10:
                break
            if i == k or j == k:
                continue
            ids = tuple(sorted((i, j, k)))
            if ids in seen or any(h in prior and prior[h] not in ids for h in ids):
                continue
            total = relaxed.without_duplicates(ids, x * y * z)
            if total * partner[a | b | c] < floor - 1e-10:
                continue
            seen.add(ids)
            if len(seen) > 18_000:
                raise UseMILP
            points = _credit_bound(ids, direct, credits)
            risk = tuple(sorted(n for h in ids for n in risk_keys[h])) if risk_keys else ()
            groups[a | b | c, risk].append((points, total, ids))
    for values in groups.values():
        values.sort(reverse=True)
    return groups


def _pair_bounds(sides, award, floor, cohorts, check, screen, direct, credits):
    # A stream per left-hand triple; the matching right list is already
    # ordered lexicographically. Only the next eligible pair is materialized.
    queue, serial = [], count()
    if len(sides) == 1:
        sides.append({(0, ()): [(0, 1., ())]})
    if len(sides[0]) * len(sides[1]) > 50_000:
        raise UseMILP

    budget = 4_000_000

    def push(left, right, scale, pos, bonus):
        nonlocal budget
        points, gain, ids = left
        for h in range(pos, len(right)):
            budget -= 1
            if budget < 0:
                raise UseMILP
            extra, factor, other = right[h]
            damage = gain * factor * scale
            if damage >= floor - 1e-10:
                heappush(queue, (-(points + extra + bonus), -damage, next(serial),
                                  ids + other, left, right, scale, h + 1, bonus))
                return

    for ((a, _), lvalues), ((b, _), rvalues) in product(sides[0].items(), sides[1].items()):
        check()
        scale = award[a | b]
        best_l, best_r = (max(v[1] for v in values) for values in (lvalues, rvalues))
        if scale * best_l * best_r < floor - 1e-10:
            continue
        bonus = 0
        if screen:
            # All joins of these two groups have the same survival terms.
            # Evaluate the same literal rule the result dialog will display.
            defense = cohorts.model.survival
            ids = lvalues[0][2] + rvalues[0][2]
            risk = defense.evaluate([cohorts.representatives[h] for h in ids])
            if not defense.permits(risk):
                continue
            bonus = risk['bonus']
        ls = [v for v in lvalues if scale * v[1] * best_r >= floor - 1e-10]
        rs = [v for v in rvalues if scale * v[1] * best_l >= floor - 1e-10]
        if len(ls) > len(rs):
            ls, rs = rs, ls
        if len(queue) + len(ls) > 8_000:
            raise UseMILP
        for points, gain, ids in ls:
            push((points, gain, ids), rs, scale, 0, bonus)
    # A nonstacking effect on both sides (including base vs enhanced
    # recovery) was counted twice in the side sums. Refine after joining;
    # re-sort delayed candidates against the best remaining raw bound.
    ready = []
    while queue or ready:
        check()
        if ready and (not queue or ready[0][:2] <= queue[0][:2]):
            p, d, _, ids = heappop(ready)
            yield p, d, ids
            continue
        p, d, seq, ids, left, right, scale, pos, bonus = heappop(queue)
        adjusted = -(_credit_bound(ids, direct, credits) + bonus)
        if adjusted == p:
            yield p, d, ids
        else:
            heappush(ready, (adjusted, d, seq, ids))
            if len(ready) > 12_000:
                raise UseMILP
        push(left, right, scale, pos, bonus)


def _sums(lists, check):
    """Lazy descending sums of sorted streams. The unique parent of a rank
    vector decrements its first nonzero coordinate, so no visited set is needed.
    """
    sources = [iter(v) for v in lists]
    prefix = [[] for _ in sources]
    todo = []

    def push(ranks):
        bound, ids = 0, ()
        for j, pos in enumerate(ranks):
            if pos == len(prefix[j]):
                row = next(sources[j], None)
                if row is None:
                    return
                prefix[j].append(row)
            points, selected = prefix[j][pos]
            bound += points
            ids += selected
        heappush(todo, (-bound, ranks, ids))

    push((0,) * len(sources))
    for step in count():
        if not todo:
            return
        if not step % 256:
            check()
            if step >= 80_000 or len(todo) > 12_000:
                raise UseMILP
        neg, ranks, ids = heappop(todo)
        yield -neg, ids
        for j, pos in enumerate(ranks):
            push(ranks[:j] + (pos + 1,) + ranks[j + 1:])
            if pos:
                break


def _score_triples(choices, prior, credits, direct, check):
    # Reorder the additive stream by a tighter bound: one credit per
    # non-stacking effect. All credits in this table are nonnegative.
    seen, ready = set(), []
    for bound, picks in _sums(choices, check):
        while ready and -ready[0][0] >= bound:
            neg, ids = heappop(ready)
            yield -neg, ids
        ids = tuple(sorted(picks))
        if (ids in seen or len(set(ids)) != 3 or
                any(i in prior and prior[i] not in ids for i in ids)):
            continue
        seen.add(ids)
        if len(seen) > 15_000:
            raise UseMILP
        points = _credit_bound(ids, direct, credits)
        heappush(ready, (-points, ids))
    while ready:
        neg, ids = heappop(ready)
        yield -neg, ids


def _score_bounds(vessel, modes, cohorts, direct, credits, prior, groups, minimum, check):
    from core.loadout_goals import CLAW
    from core.loadout_optimizer import _satisfies
    items, model = cohorts.representatives, cohorts.model
    bonus = model.cfg['synergy'] if model else 0
    groups = list(groups)
    if model and model.cfg['beast_claw']:
        groups.append([{'kind': 'affix', 'name': CLAW}])
    required = (1 << len(groups)) - 1
    masks, slots = [], defaultdict(list)
    for i, item in enumerate(items):
        masks.append(sum(1 << h for h, g in enumerate(groups) if any(_satisfies(item, e) for e in g)))
        points = direct[i] + sum(p for _, p in credits[i])
        for colour in (item['color'], '*'):
            slots[item['relic_type'], colour].append((points, (i,)))
    sides = []
    for mode in modes:
        colours = _slots(vessel['normal_en' if mode == 'normal' else 'deep_en'])
        choices = [sorted(slots[mode, c], reverse=True) for c in colours]
        sides.append(_score_triples(choices, prior, credits, direct, check))
    # Two sides can compete for the same activation. Delay a pair only
    # until its recomputed bound reaches the head of the raw stream.
    ready = []
    defense = model.survival if model else None
    screen = model and (model.cfg['curse_policy'] != 'free' or
                        model.cfg['ko_max'] < 100 or model.cfg['stable_min'])
    for bound, ids in _sums(sides, check):
        if minimum is not None and bound + bonus < minimum:
            break
        while ready and -ready[0][0] >= bound + bonus:
            yield heappop(ready)
        found = 0
        for h in ids:
            found |= masks[h]
        if found != required:
            continue
        # This is only a necessary condition. Distinct occurrences and actual
        # activation (including unscored earlier replacements) stay in MILP.
        points = _credit_bound(ids, direct, credits)
        if screen:
            risk = defense.evaluate([items[h] for h in ids])
            if not defense.permits(risk):
                continue
            points += risk['bonus']
        if minimum is None or points >= minimum:
            heappush(ready, (-points, 0, ids))
            if len(ready) > 12_000:
                raise UseMILP
    while ready:
        yield heappop(ready)


def ranked_sets(vessel, modes, relaxed, floor, allowed, cohorts, cost, effects,
                blocked, verify, cancelled, groups, minimum):
    def check():
        if cancelled and cancelled():
            raise InterruptedError('搜索已停止，已完成的批次仍可查看。')

    credits = defaultdict(list)
    for (_, name), (points, owners) in effects.items():
        key = name
        if kind := _initial_kind(name):
            key = ('initial', kind)
        elif name.startswith('装备三把以上类别为') and '提升攻击力' in name:
            key = ('weapon-buff',)
        for h in owners:
            credits[h].append((key, points))
    prior = {b: a for a, b in cohorts.precedences}
    if relaxed is None:
        stream = _score_bounds(vessel, modes, cohorts, -cost, credits, prior, groups, minimum, check)
    else:
        risk_keys = _risk_keys(cohorts.representatives, cohorts.model.survival)
        sides = []
        for mode in modes:
            colours = _slots(vessel['normal_en' if mode == 'normal' else 'deep_en'])
            choices = [[row for row in relaxed.slots[mode, c] if allowed[row[1]]] for c in colours]
            partner = relaxed.partner(vessel, modes, mode)
            sides.append(_triples(choices, prior, -cost, credits, check, partner, floor, relaxed, risk_keys))
        stream = _pair_bounds(sides, relaxed.award, floor, cohorts, check,
                              bool(risk_keys), -cost, credits)
    todo = next(stream, None)
    ready, serial, attempts = [], count(), 0
    while ready or todo:
        check()
        if ready:
            score, damage, _, key, row = ready[0]
            if key in blocked:
                heappop(ready)
                continue
            if not todo or score < todo[0] or (score == todo[0] and damage <= todo[1] + 1e-11):
                heappop(ready)
                attempts = 0
                yield row
                continue
        pts, bound, ids = todo
        todo = next(stream, None)
        key = frozenset(cohorts.representatives[h]['id'] for h in ids)
        if key in blocked:
            continue
        attempts += 1
        if attempts > 40 or len(ready) > 250:
            raise UseMILP
        row = verify(ids)
        if row is not None:
            score = -row['score']
            damage = -row['combat']['damage'] if relaxed else 0
            if score < pts or damage < bound - 1e-10:
                raise RuntimeError('配装上界与核验不一致，已停止搜索')
            heappush(ready, (score, damage, next(serial), key, row))
