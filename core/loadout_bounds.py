"""Certified item bounds for a fixed damage floor.

In a relaxation we keep colours, distinct IDs and the two once-only route
flags, but ignore score, survival, order and optional requirements. Repeating a
positive one-shot bonus in this bound is optimistic; a one-shot penalty can be
omitted. A relic is removed only if even this relaxation misses the floor.
"""
from collections import defaultdict
from heapq import nlargest
from itertools import product

from core.loadout_goals import CLAW, GAOL, INVADER
from core.loadout_optimizer import _is_repeatable, _slots


class DamageBounds:
    def __init__(self, items, model, *, claw):
        self.size = len(items)
        self.slots = defaultdict(list)
        self.cache = {}
        self.once = defaultdict(list)
        self.award = {mask: (model.event(mask & 1, mask & 2) if not claw or mask & 4 else 0)
                      for mask in range(8)}
        for i, item in enumerate(items):
            mode, names = item['relic_type'], item['affixes']
            mask = int(GAOL in names) | 2 * (INVADER in names) | 4 * (claw and CLAW in names)
            gain = 1.
            for name in names:
                rate = model.factor(name)
                if _is_repeatable(mode, name):
                    gain *= rate
                elif rate > 1:
                    self.once[i].append((name, rate))
                    gain *= rate
            for colour in (item['color'], '*'):
                self.slots[mode, colour].append((gain, i, mask))
        self.best = {}
        for slot, options in self.slots.items():
            groups = defaultdict(list)
            for row in options:
                groups[row[2]].append(row)
            # With three positions, at most two better IDs can be occupied.
            self.best[slot] = [row for rows in groups.values() for row in nlargest(3, rows)]

    def without_duplicates(self, ids, gain):
        """Tighten the optimistic product for a fixed (partial) selection."""
        used = set()
        for i in ids:
            for name, rate in self.once.get(i, ()):
                if name in used:
                    gain /= rate
                used.add(name)
        return gain

    def _triples(self, mode, colours):
        key = mode, tuple(sorted(colours))
        if key in self.cache:
            return self.cache[key]
        side = defaultdict(float)
        with_item = defaultdict(dict)
        for colour in set(colours):
            others = list(colours)
            others.remove(colour)
            a, b = (self.best.get((mode, c), ()) for c in others)
            pairs = defaultdict(list)
            for (x, j, s), (y, k, t) in product(a, b):
                if j != k:
                    pairs[s | t].append((x * y, j, k))
            # The top pair works for every forced item except its two members.
            # Precompute the best replacements for just these two exclusions.
            for mask, options in pairs.items():
                top, j, k = max(options)
                except_for = {i: max((p for p, u, v in options if i != u and i != v), default=0)
                              for i in (j, k)}
                for gain, i, flags in self.slots[mode, colour]:
                    total = gain * except_for.get(i, top)
                    state = flags | mask
                    if total > with_item[i].get(state, 0):
                        with_item[i][state] = total
                        side[state] = max(side[state], total)
        self.cache[key] = side, with_item
        return side, with_item

    def partner(self, vessel, modes, current):
        """Best opposite side (including route factor) by current flag mask."""
        if len(modes) == 1:
            return self.award
        mode = next(m for m in modes if m != current)
        colours = _slots(vessel['normal_en' if mode == 'normal' else 'deep_en'])
        opposite, _ = self._triples(mode, colours)
        return {mask: max((gain * self.award[mask | flags] for flags, gain in opposite.items()),
                          default=0.) for mask in self.award}

    def for_vessel(self, vessel, modes):
        upper = [0.] * self.size
        for mode in modes:
            colours = _slots(vessel['normal_en' if mode == 'normal' else 'deep_en'])
            _, forced = self._triples(mode, colours)
            other = self.partner(vessel, modes, mode)
            for i, options in forced.items():
                upper[i] = max((gain * other[mask] for mask, gain in options.items()), default=0.)
        return upper
