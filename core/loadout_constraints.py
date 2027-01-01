"""Binary model extensions shared by both search paths. All indices below
``start`` refer to variables in the original assignment and preference MILP.
"""
from collections import defaultdict
import math

from core.loadout_goals import ROUTES
from core.loadout_survival import RED, CURSES, PERMANENT
from core.loadout_optimizer import _is_repeatable

# Keep solver tolerances small relative to differences between close products.
LOG_SCALE = 1000.0


class CombatRows:
    def __init__(self, start, candidates, model):
        self.length = start
        self.rows = []
        self.damage = defaultdict(float)
        self.model = model
        self.guards = []
        self.credit = None
        self.lookup = defaultdict(list)
        self.switches = {}
        if model is None:
            return
        for i, item in enumerate(candidates):
            for name in item['affixes']:
                self.lookup[item['relic_type'], name].append(i)
        if model.cfg['mode'] != 'score':
            self._damage()
        self._survival()

    def binary(self):
        self.length += 1
        return self.length - 1

    def require(self, coefficients, lo=-math.inf, hi=math.inf):
        self.rows.append((coefficients, lo, hi))

    def present(self, indices):
        """An OR, in *both* directions. Optional point credits are not flags."""
        indices = frozenset(indices)
        if len(indices) == 1:
            return next(iter(indices))
        if indices not in self.switches:
            switch = self.binary()
            self.switches[indices] = switch
            coefficients = dict.fromkeys(indices, 1)
            self.require({**coefficients, switch: -1}, lo=0)
            # At most six individual relics can be equipped.
            self.require({**coefficients, switch: -6}, hi=0)
        return self.switches[indices]

    def all_copies(self, name):
        return self.lookup.get(('normal', name), []) + self.lookup.get(('deepnight', name), [])

    def _damage(self):
        singles = defaultdict(list)
        for (mode, name), indices in self.lookup.items():
            rate = self.model.factor(name)
            if rate == 1:
                continue
            if _is_repeatable(mode, name):
                for i in indices:
                    self.damage[i] += LOG_SCALE * math.log(rate)
            else:
                singles[name].extend(indices)
        for name, indices in singles.items():
            self.damage[self.present(indices)] += LOG_SCALE * math.log(self.model.factor(name))
        g, i = (self.present(self.all_copies(n)) for n in ROUTES)
        event = self.model.event
        g_log = math.log(event(True, False))
        i_log = math.log(event(False, True))
        self.damage[g] += LOG_SCALE * g_log
        self.damage[i] += LOG_SCALE * i_log
        # For a shared two-route mixture the log expectation can have a
        # nonzero interaction. One AND flag accounts for it exactly.
        interaction = math.log(event(True, True)) - g_log - i_log
        if abs(interaction) > 1e-14:
            both = self.binary()
            self.require({both: 1, g: -1}, hi=0)
            self.require({both: 1, i: -1}, hi=0)
            if g != i:
                self.require({both: 1, g: -1, i: -1}, lo=-1)
            else:
                self.require({both: 1, g: -1}, lo=0)
            self.damage[both] += LOG_SCALE * interaction

    def conjunction(self, positive, negative=()):
        pos, neg = set(positive), set(negative)
        if pos & neg:
            return self.present([])
        if not neg and len(pos) == 1:
            return next(iter(pos))
        z = self.binary()
        for j in pos:
            self.require({z: 1, j: -1}, hi=0)
        for j in neg:
            self.require({z: 1, j: 1}, hi=1)
        self.require({**dict.fromkeys(pos, -1), **dict.fromkeys(neg, 1), z: 1}, lo=1 - len(pos))
        return z

    def _survival(self):
        from collections import Counter
        cfg, defense = self.model.cfg, self.model.survival
        policy = cfg['curse_policy']
        count = Counter(i for n in CURSES for i in self.all_copies(n))
        present = self.present
        red = present(self.all_copies(RED))
        if policy == 'force':
            self.require({red: 1}, 1, 1)
            self.require(count, 1, 1)
        elif policy == 'paired':
            expr = dict(count)
            expr[red] = expr.get(red, 0) - 1
            self.require(expr, hi=0)
        elif policy != 'free':
            self.require(count, hi=0 if policy == 'ban' else 1)

        def matching(names):
            return [i for n in names for i in self.all_copies(n)]

        if (cfg['synergy'] and cfg['proc_rate'] and cfg['exposure'] and cfg['external'] == 'none'):
            # Optional, user-priced utility of the PAIR, never an unconditional
            # conversion of a native curse. The policy guarantees N <= 1.
            self.credit = self.conjunction([red, present(matching(defense.active))],
                                           [present(matching(PERMANENT))])
        if cfg['ko_max'] == 100 and not cfg['stable_min']:
            return
        terms = defaultdict(list)
        unique = defaultdict(list)
        for (mode, name), indices in self.lookup.items():
            t = defense.term(mode, name)
            if t and t.unique:
                unique[name, t].extend(indices)
            elif t:
                for i in indices:
                    terms[i].append(t)
        for (_, t), indices in unique.items():
            terms[present(indices)].append(t)
        if cfg['stable_min']:
            self.guards.append(RiskSurface(defense, terms, stable=True))
        if cfg['ko_max'] < 100:
            exempt = None
            if cfg['ko_max'] >= 100 - cfg['proc_rate']:
                # Even if the hit is lethal, a qualified proc can be sufficient
                # for the user's probability cap. It never raises stable EHP.
                exempt = red if cfg['external'] != 'none' else self.conjunction(
                    [red, present(matching(defense.active | PERMANENT.keys()))])
            self.guards.append(RiskSurface(defense, terms, exempt=exempt))
        for guard in self.guards:
            self.require(*guard.tangent())

    def separate(self, x):
        for guard in self.guards:
            cut = guard.tangent(x)
            if cut:
                yield cut


class RiskSurface:
    """Separate an exact discrete constraint by supporting hyperplanes.

    log(F/H) = log(sum_j w_j exp(a_j x)) + b x - log(H0 + h x) + const.
    This is convex, so the tangent at an unsafe integer solution excludes that
    solution without excluding any safe one. Never average elemental logs or
    multiply flat HP additions. A valid optimum of the relaxation proves the
    optimum of the restricted set. Ties at lethal HP count as a KO.
    """
    def __init__(self, defense, terms, *, stable=False, exempt=None):
        cfg = defense.cfg
        self.base = cfg['base_hp']
        self.target = cfg['stable_min'] if stable else cfg['hit'] * 100 / cfg['current_hp']
        self.stable, self.exempt = stable, exempt
        self.weights = (defense.phys * defense.external[0],
                        (1 - defense.phys) * defense.external[defense.index])
        self.terms = {}
        for j, effects in terms.items():
            common = math.prod(t.hp for t in effects)
            if not stable:
                common /= math.prod(t.window * t.common for t in effects)
            a, b = (math.log(math.prod(t.rates[k] for t in effects) / common)
                    for k in (0, defense.index))
            flat = sum(t.flat for t in effects)
            if a or b or flat:
                self.terms[j] = (a, b, flat)

    def tangent(self, x=None):
        if x is not None and self.exempt is not None and x[self.exempt] > .5:
            return None
        active = [] if x is None else [j for j in self.terms if x[j] > .5]
        u, v = (w * math.exp(sum(self.terms[j][k] for j in active))
                for k, w in enumerate(self.weights))
        base = self.base + sum(self.terms[j][2] for j in active)
        if base <= 0:
            raise ValueError('遗物调整后的血量无效')
        value = LOG_SCALE * math.log((u + v) * self.target / base)
        if x is not None and (value <= 1e-9 if self.stable else value < -1e-9):
            return None
        if x is not None and value < 1e-4:
            # A strict KO boundary cannot be encoded by shifting every
            # tangent inward: it would discard genuinely survivable hits.
            # For equality or solver-sized violations forbid exactly this
            # assignment of risk terms, unless the red proc permits it.
            coeff = {j: (1 if x[j] > .5 else -1) for j in self.terms}
            if self.exempt is not None:
                coeff[self.exempt] = coeff.get(self.exempt, 0) - 1
            return coeff, -math.inf, len(active) - 1
        coeff = {j: LOG_SCALE * ((a * u + b * v) / (u + v) - flat / base)
                 for j, (a, b, flat) in self.terms.items()}
        rhs = sum(coeff[j] for j in active) - value + 1e-9
        if self.exempt is not None:
            big_m = max(0, sum(max(0, c) for c in coeff.values()) - rhs)
            coeff[self.exempt] = coeff.get(self.exempt, 0) - big_m
        return coeff, -math.inf, rhs
