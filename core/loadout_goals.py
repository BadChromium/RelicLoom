"""Scenario physics for the loadout solver. No screening or save-file dependencies.

An affix grade is a preference, never evidence of a numeric effect. Only the
selected scene contributes to the optimization. Other scenes are comparisons.
"""
from functools import lru_cache
import math

from core.loadout_metrics import effect
from core import loadout_survival as life
from core.loadout_optimizer import _is_repeatable

MODES = {'score': '综合配装', 'peak': '极限输出', 'balanced': '均衡配装'}
CLAW = '出击时，武器祷告改为兽爪'
INVADER = '每次打倒黑夜入侵者，能提升攻击力'
GAOL = '每次打倒封印监牢里的囚犯，能提升攻击力'
FAMILY = '【复仇者】与家人并肩战斗期间，能强化自身'
LOW_ATTACK = '血量没有全满时，降低攻击力'
ROUTES = (GAOL, INVADER)
# Catalogue and in-game display strings for 7060000 and 6850700 differ.
# Only normalize exact, verified pairs, on working copies. Never match an
# unrelated class trait just because its description contains 降低减伤率.
DOUBLE_HOOK = '【追踪者】技艺的使用次数+1'
ALIASES = {'每次打倒封印监牢里的囚犯，能永久性提升攻击力': GAOL, life.ROLL_ALT: life.ROLL,
           **{'【追踪者】技艺的使用次数' + suffix: DOUBLE_HOOK for suffix in ('＋１', '＋1', '+１')}}
ELEMENTS = life.ELEMENTS
# The model is explicitly the chosen damage component, not summed hit damage.
# Force the component on mixed schools rather than silently stacking all types.
COMPONENTS = ('自动', *ELEMENTS)

DEFAULTS = dict(**life.BASE, mode='score', scene='', component='自动', ratio=95,
                gaols=1, invaders=3, alt_weight=0, alt_gaols=0, alt_invaders=0,
                family=False, beast_claw=False, full_hp=True, three_weapon='', temporary=False)
RANGES = {**life.LIMITS, 'ratio': (1, 100), 'gaols': (0, 10), 'invaders': (0, 10),
          'alt_weight': (0, 100), 'alt_gaols': (0, 10), 'alt_invaders': (0, 10)}
CHOICES = {**life.ENUMS, 'mode': MODES, 'component': COMPONENTS}


def normalize_goal(settings=None):
    if settings is None:
        settings = {}
    if not isinstance(settings, dict) or settings.keys() - DEFAULTS.keys():
        raise ValueError('无法识别的配装目标参数，请检查场景设置')
    cfg = {**DEFAULTS, **settings}
    for key, value in cfg.items():
        if (type(value) is not type(DEFAULTS[key]) or
                key in CHOICES and value not in CHOICES[key] or
                key in RANGES and not RANGES[key][0] <= value <= RANGES[key][1]):
            raise ValueError('配装场景参数无效：' + key)
    if cfg['curse_policy'] == 'free' and cfg['synergy']:
        raise ValueError('联动加分需要限制易伤至多一条')
    return cfg


def _preference(scene):
    # Explicitly expose (and allow changing) the inferred attack in the UI.
    label, tags = scene
    specific = any(tag.startswith('school:') for tag in tags)
    technique = 'skill' in tags and bool({'physical', 'element'} & tags)
    weapon = any(tag.startswith('weapon:') for tag in tags)
    action = bool({'counter', 'critical', 'pot'} & tags)
    status = bool({'poison', 'rot', 'frost'} & tags)
    return specific, technique, action, weapon, status, label.endswith('基础')


def scenes_for(metrics):
    scenes = list(metrics.scenarios)
    # A school alone is enough to select its own spell/prayer. A preset can
    # omit the general affix, or the player may disable the deep slots.
    names = set().union(*metrics.allowed.values())
    extra = set()
    for suffix, kind in (('的魔法', '强化魔法'), ('的祷告', '强化祷告')):
        if any(n.startswith('强化') and n.endswith(suffix) for n in names):
            extra.add(kind)
    if extra:
        scenes = metrics._scenarios(names | extra)
    if len(scenes) == 1 and scenes[0][1] == {'all'}:
        scenes += [('通用物理／基础', {'physical', 'all'}), ('通用属性／基础', {'element', 'all'})]
    return sorted(scenes, key=_preference, reverse=True)


@lru_cache(maxsize=2048)
def _rate(name):
    return effect(name)


class CombatModel:
    def __init__(self, metrics, settings=None):
        self.cfg = cfg = normalize_goal(settings)
        self.hero = metrics.hero
        if cfg['beast_claw'] and self.hero != '复仇者':
            raise ValueError('只有复仇者能指定开局兽爪')
        self.survival = life.Survival(cfg, self.hero)
        self.scenes = scenes_for(metrics)
        self.scene = cfg['scene'] or self.scenes[0][0]
        if self.scene not in dict(self.scenes):
            raise ValueError('原攻击场景已不适用，请重新选择场景。')
        self.scenes.sort(key=lambda pair: pair[0] != self.scene)
        self.scopes = set(self.scenes[0][1])
        component = cfg['component']
        if component != '自动':
            self.scopes.difference_update({'physical', 'element', *ELEMENTS})
            self.scopes.update({'physical'} if component == '物理' else {'element', component})
            self.scene += '／仅' + component
            self.scenes[0] = (self.scene, self.scopes)
        self.weapons = sorted(n for n in set().union(*metrics.allowed.values())
                              if n.startswith('装备三把以上类别为') and n.endswith('能提升攻击力'))
        if cfg['three_weapon'] and cfg['three_weapon'] not in self.weapons:
            raise ValueError('三把武器条件已不适用，请重新选择场景。')
        self.routes = [(1 - cfg['alt_weight'] / 100, cfg['gaols'], cfg['invaders']),
                       (cfg['alt_weight'] / 100, cfg['alt_gaols'], cfg['alt_invaders'])]

    def event(self, gaol, invader):
        # Joint route expectation, NOT the product of marginal expectations.
        return sum(w * (1.05 ** g if gaol else 1) * (1.07 ** i if invader else 1)
                   for w, g, i in self.routes)

    def factor(self, name, scopes=None):
        """Individual non-route factors, before stacking. Omit unpriced effects."""
        cfg = self.cfg
        if name == FAMILY:
            return 1.10 if self.hero == '复仇者' and cfg['family'] else 1
        if name == LOW_ATTACK:
            return 1 if cfg['full_hp'] else .915
        if name in ROUTES:
            return 1
        tag, rate = _rate(name)
        if tag not in (self.scopes if scopes is None else scopes):
            return 1
        if name.startswith('装备三把以上'):
            return 1 + rate if name == cfg['three_weapon'] else 1
        if tag == 'counter_bonus':
            return 1  # HP-dependent flat hit, not a general 65% multiplier.
        if tag == 'combo':
            return 1.09  # 7037600, highest single stage, not sum of stages.
        if tag in ('all', 'poison_rot_bonus') or name.startswith(('涂抹', '切换武器', '附加属性')):
            if not cfg['temporary'] or name.startswith('出现异常状态量表'):
                return 1
        return 1 + rate

    def evaluate(self, relics, scopes=None):
        seen, factors = set(), []
        for relic in relics:
            for name in relic['affixes']:
                name = ALIASES.get(name, name)
                if name in seen and not _is_repeatable(relic['relic_type'], name):
                    continue
                seen.add(name)
                rate = self.factor(name, scopes)
                if rate != 1:
                    factors.append((name, rate))
        g, i = GAOL in seen, INVADER in seen
        if self.cfg['alt_weight'] and (g or i):
            factors.append(('两条路线加权（' + '、'.join(n for n in ROUTES if n in seen) + '）', self.event(g, i)))
        else:
            if g:
                factors.append((GAOL, self.event(True, False)))
            if i:
                factors.append((INVADER, self.event(False, True)))
        values = {'damage': math.prod(v for _, v in factors), 'factors': factors}
        if scopes is None:
            values['risk'] = self.survival.evaluate(relics)
        return values
