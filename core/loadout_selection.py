"""Read-only, one independent result per explicitly selected loadout pair."""
from dataclasses import dataclass


@dataclass(frozen=True)
class BuildPair:
    hero: str
    name: str
    normal_id: str
    deep_id: str

    @property
    def key(self):
        return '|'.join((self.hero, self.normal_id, self.deep_id))

    @property
    def code(self):
        return self.normal_id.removeprefix('build_').removesuffix('_normal')

    @property
    def wylder(self):
        return (self.hero == '追踪者' and self.name == '追踪者｜拳套减伤'
                and self.normal_id == 'build_W5_fist_normal' and self.deep_id == 'build_W5_fist_deepnight')

    @property
    def specialist(self):
        from core.raider_optimizer import STYLES
        return self.wylder or (self.hero == '无赖' and self.code in STYLES
                               and self.name == '无赖｜' + STYLES[self.code])


def active_pairs(presets):
    """Do not guess the partner of a disabled, renamed, or unpaired entry."""
    result = []
    for pid, normal in presets.normal_dedicated.items():
        if not pid.startswith('build_') or not pid.endswith('_normal'):
            continue
        did = pid.removesuffix('_normal') + '_deepnight'
        deep = presets.deepnight_whitelist_dedicated.get(did)
        if not deep or normal.get('id') != pid or deep.get('id') != did:
            continue
        if not normal.get('is_active', True) or not deep.get('is_active', True):
            continue
        name = normal.get('name', '')
        if not isinstance(name, str):
            continue
        hero, _, title = name.partition('｜')
        if hero and title and name == deep.get('name'):
            result.append(BuildPair(hero, name, pid, did))
    return result


def _solve_pair(pair, items, vessels, presets, scoring, groups, goal, min_ratio, require_red, cancelled, wylder_hook):
    from core.loadout_goals import normalize_goal
    from core.loadout_optimizer import optimize
    from core.raider_optimizer import recommend, Rules

    # Share the strict AND/OR, exclusion and official-ID validation. In
    # particular a malformed saved requirement is not an empty list.
    Rules(groups)
    if not isinstance(goal, dict):
        raise ValueError('该流派的配装目标格式无效')
    options = dict(required_groups=groups, goal=normalize_goal(goal), cancelled=cancelled)
    if pair.specialist:
        if pair.wylder:
            from core.wylder_optimizer import recommend as wylder
            solution = wylder(items, vessels, presets, scoring, hook=wylder_hook,
                              require_red=require_red, **options)
        else:
            solution = recommend(items, vessels, presets, scoring, fist=pair.code == 'R07',
                                 require_red=require_red, **options)
        if solution['status'] not in ('ready', 'transition'):
            return None, solution.get('message') or '无解：找不到符合要求的减伤方案'
        label = '过渡方案' if solution['status'] == 'transition' else '减伤推荐'
        return solution, label + ' · ' + solution['hook_label'] if pair.wylder else label

    page = optimize({'id': 'manual', 'hero': pair.hero}, items, vessels, presets, scoring,
                    normal_preset_id=pair.normal_id, deepnight_preset_id=pair.deep_id,
                    min_ratio=min_ratio, page_size=1, time_limit=30, solver_threads=1, **options)
    if not page or not page['solutions']:
        return None, '无解：请检查器皿颜色、库存和已保存的必备条件'
    solution = page['solutions'][0]
    if solution['status'] != 'optimal':
        return None, '求解未完成，未确认最优解'
    label = {'score': '综合', 'peak': '极限', 'balanced': '均衡'}[options['goal']['mode']]
    return solution, label + '最优'


def reservation_keys(entries, snapshot):
    """Collect complete cards from the verified snapshot, never from a score breakdown."""
    from core.relic_matcher import reservation_key

    index = {row['id']: row for row in snapshot}
    selected = {row['id'] for _, solution, _ in entries if solution for row in solution['relics']}
    if not selected or len(index) != len(snapshot) or not selected <= index.keys():
        raise ValueError('无法核对配装遗物，请刷新库存后重新计算')
    return frozenset(reservation_key(index[key]['relic_type'], index[key]['affixes']) for key in selected)


def selected_results(pairs, items, vessels, presets, scoring, rules, goals, *,
                     min_ratio=.75, require_red=False, wylder_hook='auto', cancelled=lambda: False):
    """Yield a result or an explicit failure per request. Never retry with weaker rules."""
    inventory = {item['id']: item['relic_type'] for item in items}
    if len(inventory) != len(items):
        raise ValueError('库存编号重复，请重新刷新库存')
    for pair in pairs:
        if cancelled():
            break
        try:
            solution, message = _solve_pair(pair, items, vessels, presets, scoring,
                                            rules.get(pair.key, []), goals.get(pair.key, {}),
                                            min_ratio, require_red, cancelled, wylder_hook)
            if solution is not None:
                rows = solution['relics']
                if (len(rows) != 6 or len({row['id'] for row in rows}) != 6 or
                        any(inventory.get(row['id']) != row['relic_type'] or
                            row['relic_type'] != ('normal' if i < 3 else 'deepnight')
                            for i, row in enumerate(rows))):
                    raise ValueError('六个槽位的库存核验失败，请刷新后重试')
        except InterruptedError:
            break
        except (TimeoutError, ValueError, RuntimeError) as exc:
            solution, message = None, str(exc) or '求解未完成'
        except Exception as exc:
            solution, message = None, f'求解失败：{type(exc).__name__}：{exc}'
        if cancelled():
            break
        yield pair, solution, message
