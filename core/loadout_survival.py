"""Conditional mitigation. The stable, vulnerable and averaged views differ.

Affixes in inventory snapshots have canonical text, not parameter IDs. Match
only verified exact names; neither grades nor substrings identify a trigger.
"""
from collections import Counter
from dataclasses import dataclass
import math

ELEMENTS = ('物理', '魔力', '火', '雷', '圣')
ROLL = '闪避后的当下，降低减伤率'
ROLL_ALT = '闪避后的当下，受伤时损伤加剧'
RED = '减伤率降低时，偶尔会让敌人攻击失效'  # 7037800, not the blue variant
# 6850700 / 6850800 / 6850900, in that order. Copies vs combat layers are
# intentionally different counts. A weapon/talisman is not an equipped curse.
CURSES = {ROLL: ('roll', 1.45),
          '连续闪避时，降低减伤率': ('chain', 1.35),
          '使用圣杯瓶时，降低减伤率': ('flask', 1.45)}
POLICIES = {'limit': '至多一条', 'ban': '全部禁止', 'paired': '仅红安定可带，至多一条',
            'force': '必带红安定＋恰好一条', 'free': '不限（原综合分）'}
WINDOWS = {'equipped': '所带易伤同时触发', 'none': '均未触发', 'roll': '仅闪避后',
           'chain': '仅连续闪避', 'flask': '仅使用圣杯瓶'}
SOURCES = {'none': ('无', 1, 1), 'scorpion': ('对蝎 · 物理 +3%', 1.03, 1),
           'phys6': ('武器 · 物理 +6%', 1.06, 1), 'phys8': ('武器 · 物理 +8%', 1.08, 1),
           'elem6': ('武器 · 属性 +6%', 1, 1.06), 'elem8': ('武器 · 属性 +8%', 1, 1.08),
           'other': ('其他已确认状态（来伤已含代价）', 1, 1)}
BASE = dict(curse_policy='limit', window='equipped', external='none', layers=1,
            base_hp=1000, current_hp=60, incoming='物理', physical_share=0,
            hit=500, exposure=10, proc_rate=20, residual=1, ko_max=100,
            stable_min=0, synergy=0, churches=0, revived=False, knocked=False,
            max_stats=True)
LIMITS = {'layers': (1, 5), 'base_hp': (600, 5000), 'current_hp': (1, 100),
          'physical_share': (0, 100), 'hit': (1, 20000), 'exposure': (0, 100),
          'proc_rate': (0, 100), 'residual': (0, 1), 'ko_max': (0, 100),
          'stable_min': (0, 20000), 'synergy': (0, 30), 'churches': (0, 10)}
ENUMS = {'curse_policy': POLICIES, 'window': WINDOWS, 'external': SOURCES,
         'incoming': ELEMENTS}
# Vigor change at level 12+, by exact character-specific effect. Disable when
# estimating earlier levels; no interpolation of unverified intermediate values.
VIGOR = {
    '【追踪者】提升集中力，但降低生命力': -5,
    '【守护者】提升力气、灵巧，但降低生命力': -8,
    '【守护者】提升集中力、信仰，但降低生命力': -6,
    '【铁之眼】提升生命力、力气，但降低灵巧': 5,
    '【女爵】提升生命力、力气，但降低集中力': 3,
    '【无赖】提升集中力、智力，但降低生命力、耐力': -8,
    '【无赖】提升感应，但降低生命力': -4,
    '【复仇者】提升生命力、耐力，但降低集中力': 5,
    '【隐士】提升生命力、耐力、灵巧，但降低智力、信仰': 4,
    '【执行者】提升生命力、耐力，但降低感应': 5,
    '【执行者】提升灵巧、感应，但降低生命力': -7,
    '【学者】提升集中力，但降低生命力': -3,
    '【送葬者】提升灵巧，但降低生命力、信仰': -5,
}
HP = '提升血量上限'
CHURCH = '每次打倒大教堂的强敌，能提升血量上限'
BLUE = '血量偏低时，能提升减伤率'
KNOCK = '受到损伤并被弹飞时，能提升强韧度与减伤率'
REVIVED = '濒死时，降低血量上限'
FLAT = {'生命力+1': 20, '生命力+2': 40, '生命力+3': 60, '降低生命力、感应': -60}
PERMANENT = {'降低减伤率': (1.1, 1.1), '降低物理减伤率': (1.12, 1),
             '降低属性减伤率': (1, 1.12)}
REDUCTION = {name + suffix: (kind, rate) for name, kind, rates in [
    ('提升物理减伤率', '物理', (.90, .895, .88)), ('提升属性减伤率', '属性', (.94, .895, .88)),
    *(('提升' + k + '属性减伤率', k, (.90, .85, .84)) for k in ELEMENTS[1:])]
    for suffix, rate in zip(('', '+1', '+2'), rates)}


@dataclass(frozen=True)
class Defense:
    flat: int = 0
    hp: float = 1
    rates: tuple = (1, 1, 1, 1, 1)
    window: float = 1
    common: float = 1
    unique: bool = False


class Survival:
    def __init__(self, cfg, hero):
        self.cfg = cfg
        self.hero = hero
        self.index = ELEMENTS.index(cfg['incoming'])
        self.phys = cfg['physical_share'] / 100 if self.index else 1
        _, phys, elem = SOURCES[cfg['external']]
        self.external = (phys, elem, elem, elem, elem)
        self.active = {n for n, (kind, _) in CURSES.items() if cfg['window'] in ('equipped', kind)}
        self.terms = {}

    def term(self, mode, name):
        key = mode, name
        if key not in self.terms:
            self.terms[key] = self._term(mode, name)
        return self.terms[key]

    def _term(self, mode, name):
        cfg = self.cfg
        if name in FLAT:
            return Defense(flat=FLAT[name])
        if name in VIGOR and cfg['max_stats'] and name.startswith(f'【{self.hero}】'):
            return Defense(flat=20 * VIGOR[name], unique=True)
        if name == HP:
            return Defense(flat=100, unique=True) if mode == 'normal' else Defense(hp=1.1)
        if name == CHURCH and cfg['churches']:
            return Defense(hp=1.05 ** cfg['churches'], unique=True)
        if name == REVIVED and cfg['revived']:
            return Defense(hp=.75)
        if name in REDUCTION:
            kind, rate = REDUCTION[name]
            return Defense(rates=tuple(rate if k == kind or (kind == '属性' and k != '物理')
                                       else 1 for k in ELEMENTS))
        if name in PERMANENT:
            p, e = PERMANENT[name]
            return Defense(rates=(p, e, e, e, e))
        if name in self.active:
            source, penalty = CURSES[name]
            return Defense(window=penalty ** (cfg['layers'] if source == 'chain' else 1))
        if name == BLUE and cfg['current_hp'] < 40:
            return Defense(common=.84)
        if name == KNOCK and cfg['knocked']:
            return Defense(common=.80, unique=True)
        return None

    def mix(self, rates):
        return self.phys * rates[0] + (1 - self.phys) * rates[self.index]

    def permits(self, risk):
        """Literal counterpart of the curse rows and survival cuts."""
        cfg, count = self.cfg, risk['curses']
        rule = cfg['curse_policy']
        eligible = {'free': True, 'limit': count <= 1, 'ban': count == 0,
                    'paired': count <= int(risk['red']), 'force': risk['red'] and count == 1}
        return (eligible[rule] and risk['on']['ko'] * 100 <= cfg['ko_max'] + 1e-8
                and risk['stable_mix'] >= cfg['stable_min'] - 1e-8)

    def evaluate(self, relics):
        cfg = self.cfg
        terms, seen, triggers = [], set(), []
        names = Counter()
        for relic in relics:
            mode = relic['relic_type']
            for name in relic['affixes']:
                if name == ROLL_ALT:
                    name = ROLL
                names[name] += 1
                if name in self.active:
                    triggers.append(name)
                t = self.term(mode, name)
                if t and not (t.unique and name in seen):
                    terms.append(t)
                    if t.unique:
                        seen.add(name)
        hp = (cfg['base_hp'] + sum(t.flat for t in terms)) * math.prod(t.hp for t in terms)
        current = hp * cfg['current_hp'] / 100
        if current <= cfg['residual']:
            raise ValueError('当前血量过低，请检查受击设置或遗物数据')
        rates = [r * math.prod(t.rates[j] for t in terms) for j, r in enumerate(self.external)]
        stable = {k: hp / v for k, v in zip(ELEMENTS, rates)}
        raw = cfg['hit'] * self.mix(rates) * math.prod(t.common for t in terms)
        red = RED in names
        outside = cfg['external'] != 'none' or any(name in PERMANENT for name in names)
        count = sum(names[n] for n in CURSES)
        proc = cfg['proc_rate'] / 100 if red else 0
        q = cfg['exposure'] / 100

        def hit(f, possible):
            p = proc if possible else 0
            return {'p': p, 'raw': f, 'mean': (1 - p) * f + p * cfg['residual'],
                    'ko': (1 - p) if f >= current - 1e-9 else 0}
        off = hit(raw, outside)
        on = hit(raw * math.prod(t.window for t in terms), outside or bool(triggers))
        bonus = cfg['synergy'] if proc and q and not outside and triggers and count == 1 else 0
        return {'hp': hp, 'current': current, 'stable': stable, 'stable_mix': hp / self.mix(rates),
                'red': red, 'triggered': triggers, 'outside': outside, 'curses': count,
                'on': on, 'off': off, 'mean': (1 - q) * off['mean'] + q * on['mean'],
                'ko': (1 - q) * off['ko'] + q * on['ko'], 'bonus': bonus}
