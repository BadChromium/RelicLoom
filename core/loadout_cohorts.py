"""Reversible symmetry reduction for K-best search, not a score prefilter.

Every member has identical coefficients for *this* problem. Only the first
three representatives can ever be needed in a mode. Prefix selection encodes
a unique multiplicity vector. Expand the chosen pattern lazily back to real
IDs before cutting it off, even across page/worker boundaries.
"""
from collections import Counter
from itertools import combinations
import math

from core.loadout_goals import ROUTES, CLAW
from core.loadout_optimizer import _initial_kind
from core.loadout_survival import RED, CURSES, PERMANENT


class Cohorts:
    def __init__(self, items, score_maps, direct, official, groups, model):
        relevant = {a['name'] for g in groups for a in g if a['kind'] == 'affix'}
        required = {a['id'] for g in groups for a in g if a['kind'] == 'official'}
        self.direct = direct
        used = {mode: (mapping.keys() - direct[mode].keys()) | relevant
                for mode, mapping in score_maps.items()}
        if model:
            cfg = model.cfg
            for mode, names in used.items():
                if cfg['beast_claw']:
                    names.add(CLAW)
                if cfg['curse_policy'] != 'free' or cfg['ko_max'] < 100:
                    names.update((RED, *CURSES, *PERMANENT))
                vocabulary = {n for r in items if r['relic_type'] == mode for n in r['affixes']}
                if cfg['mode'] != 'score':
                    names.update(ROUTES)
                    names.update(n for n in vocabulary if model.factor(n) != 1)
                if cfg['ko_max'] < 100 or cfg['stable_min']:
                    names.update(n for n in vocabulary if model.survival.term(mode, n))
        self.model = model
        self.index = {}
        sets = {}
        for r in items:
            mode = r['relic_type']
            names = tuple(sorted(n for n in r['affixes'] if n in used[mode]))
            # An ungraded replacement may still prevent a later initial effect.
            blockers = frozenset(k for n in r['affixes'] if (k := _initial_kind(n)))
            code = r.get('official_id')
            if code not in required and str(code) not in official:
                code = None
            # Equal additive contributions need not come from the same affix.
            # All non-additive column coefficients are still compared by name.
            fixed = sum(direct[mode].get(n, 0) for n in r['affixes'])
            group = sets.setdefault((mode, r['color'], names, blockers, code, fixed), [])
            if r['id'] in self.index:
                raise ValueError('库存中的遗物实例编号重复，请先刷新库存')
            self.index[r['id']] = group
            group.append(r)
        self.representatives = []
        self.precedences = []
        for group in sets.values():
            start = len(self.representatives)
            self.representatives.extend(group[:3])
            self.precedences.extend((i - 1, i) for i in range(start + 1, len(self.representatives)))

    def exhausted(self, seen):
        """Patterns fully consumed by earlier pages; partial ones remain eligible."""
        counts, sizes = Counter(), {}
        for ids in seen:
            if not all(i in self.index for i in ids):
                continue
            mult = Counter(self.index[i][0]['id'] for i in ids)
            pattern = frozenset(item['id'] for root, n in mult.items() for item in self.index[root][:n])
            counts[pattern] += 1
            sizes[pattern] = math.prod(math.comb(len(self.index[root]), n) for root, n in mult.items())
        return {key for key, count in counts.items() if sizes[key] == count}

    def expand(self, row, seen, cancelled):
        slots = {}
        for pos, item in enumerate(row['relics']):
            group = self.index[item['id']]
            slots.setdefault(group[0]['id'], []).append(pos)
        choices = [(self.index[k], positions) for k, positions in slots.items()]
        picked = list(row['relics'])

        def visit(depth):
            if depth < len(choices):
                group, positions = choices[depth]
                for options in combinations(group, len(positions)):
                    for pos, item in zip(positions, options):
                        picked[pos] = item
                    yield from visit(depth + 1)
                return
            if cancelled is not None and cancelled():
                raise InterruptedError('搜索已停止，已完成的批次仍可查看。')
            if frozenset(r['id'] for r in picked) in seen:
                return
            if all(r['id'] == old['id'] for r, old in zip(picked, row['relics'])):
                yield row
                return
            relics = []
            active = set()
            for source, old in zip(picked, row['relics']):
                item = dict(source)
                for k in ('slot_index', 'slot_color', 'official_adjustment', 'score_contribution'):
                    item[k] = old[k]
                points = item['affix_points'] = {}
                fixed = self.direct[item['relic_type']]
                # Transfer only the assignment-dependent credits (including
                # the red synergy); reconstruct this item's own fixed ledger.
                before = Counter(old['affixes'])
                for name, count in Counter(item['affixes']).items():
                    points[name] = (old['affix_points'].get(name, 0)
                                    + fixed.get(name, 0) * (count - before[name]))
                if sum(points.values()) + item['official_adjustment'] != item['score_contribution']:
                    raise RuntimeError('同分遗物的计分明细不一致，已停止搜索')
                status = item['initial_effect_status'] = {}
                for name in item['affixes']:
                    kind = _initial_kind(name)
                    if kind:
                        status[name] = '被左侧覆盖，不计分' if kind in active else '生效'
                        active.add(kind)
                relics.append(item)
            solution = dict(row, relics=relics)
            if self.model:
                solution['combat'] = self.model.evaluate(relics)
            yield solution
        yield from visit(0)
