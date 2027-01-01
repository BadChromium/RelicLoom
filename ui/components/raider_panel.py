"""Read-only specialist recommendations, separate from manual result pagination."""
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QClipboard
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout,
                               QHBoxLayout, QLabel, QVBoxLayout, QWidget)
from qfluentwidgets import TogglePushButton, PushButton

from core import loadout_survival as life, raider_cycle as cycle, wylder_optimizer as wylder
from core.loadout_optimizer import VAMP
from core.official_relics import load_official_relics
from core.raider_optimizer import FIST, KILL, STYLES, recommend

STARTER = "Raider's Urn"
IDLE = ('点击流派，自动搭配普通和深夜各三件遗物。\n'
        '减伤优先保留原武器池；拳套减伤确保拳头改池生效。未勾选时也会比较带红安定的方案。')


def hook_picker(parent):
    box = QComboBox(parent)
    box.setAccessibleName('追踪者钩爪偏好')
    box.setToolTip(wylder.HOOK_HINT)
    for key, title in wylder.HOOK_MODES.items():
        box.addItem(title, key)
    return box


def defense_summary(result):
    launch = '有弹飞减' if result['knock'] else '无弹飞减'
    return (f"模拟血量 {result['full']:.0f}　·　偏低减 {result['low']} 条　·　{launch}"
            f"　·　虚血回复 ×{result['rally']:g}")


class RaiderWorker(QThread):
    progress = Signal(str)

    def __init__(self, args, options, *, solver=None):
        super().__init__()
        self.args, self.options = args, options
        self.solver = solver or recommend
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = self.solver(*self.args, **self.options, progress=self.progress.emit,
                                      cancelled=self.isInterruptionRequested)
        except InterruptedError:
            self.error = '已停止推荐。'
        except Exception as exc:
            self.error = '未完成推荐：' + str(exc)
        finally:
            self.args = self.options = None


def copy_text(text):
    clipboard = QApplication.clipboard()
    clipboard.setText(text, QClipboard.Clipboard)
    if clipboard.text(QClipboard.Clipboard).replace('\r\n', '\n') != text:
        raise RuntimeError('无法写入剪贴板')


def _label(text='', bold=False):
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    label.setWordWrap(True)
    if bold:
        label.setStyleSheet('font-size: 11pt; font-weight: 600;')
    label.setText(text)
    return label


def _short(item, names, hero='无赖'):
    title = names.get(item.get('official_id')) or item.get('name')
    if title:
        return title
    special = ({wylder.DOUBLE_HOOK: '双钩', wylder.BLEED: '钩爪出血'} if hero == '追踪者'
               else {cycle.WEAK: '反击命中降攻'})
    vocabulary = {**special, FIST: '拳头改池', life.BLUE: '偏低减',
                  life.KNOCK: '弹飞减', cycle.REGEN: '低血回复', life.HP: '血量上限',
                  **{k: '虚血' + k[len(VAMP[0]):] for k in VAMP},
                  **{KILL + s: '击杀回大' + s for s in ('', '+1')},
                  **{k: k.removeprefix('提升') for k in life.REDUCTION}}
    labels = [vocabulary[n] for n in vocabulary if n in item['affixes'] and
              '覆盖' not in item['initial_effect_status'].get(n, '')]
    if labels:
        return ' · '.join(labels[:3])
    return next((n for n in item['affixes'] if not n.startswith('【') or n.startswith(f'【{hero}】')), '查看完整词条')


class RaiderPanel(QWidget):
    requested = Signal(str, bool)
    stop_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = self.style_id = None
        self.starter_only = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        options = QHBoxLayout()
        self.buttons = {}
        titles = {key: '无赖 | ' + name for key, name in STYLES.items()}
        titles[wylder.STYLE] = '追踪者 | 拳套减伤'
        for key, title in titles.items():
            button = TogglePushButton(title, self)
            button.setVisible(key != wylder.STYLE)
            button.clicked.connect(lambda checked=False, k=key: self.requested.emit(k, self.starter_only))
            options.addWidget(button)
            self.buttons[key] = button
        self.hook_label = QLabel('钩爪偏好', self)
        self.hook = hook_picker(self)
        self.hook_label.setBuddy(self.hook)
        self.hook.currentIndexChanged.connect(self._rerun)
        for control in (self.hook_label, self.hook):
            options.addWidget(control)
            control.hide()
        self.red = QCheckBox('必带红安定', self)
        self.red.setToolTip('要求红色「安定的遗志」，不要求易伤词条。手动保存的硬条件仍然生效。')
        self.red.toggled.connect(self._rerun)
        options.addSpacing(8)
        options.addWidget(self.red)
        options.addStretch()
        self.stop = PushButton('停止推荐', self)
        self.stop.hide()
        self.stop.clicked.connect(self.stop_requested)
        options.addWidget(self.stop)
        layout.addLayout(options)
        self.status = _label(IDLE)
        layout.addWidget(self.status)
        self.body = QWidget(self)
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(9)
        self.title = _label(bold=True)
        body.addWidget(self.title)
        self.notice = _label()
        body.addWidget(self.notice)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.slots = []
        for column, name in enumerate(('普通遗物', '深夜遗物')):
            grid.addWidget(_label(name + '  /  从左到右', True), 0, column)
            grid.setColumnStretch(column, 1)
            for row in range(3):
                label = _label()
                label.setMargin(8)
                label.setMinimumHeight(52)
                grid.addWidget(label, row + 1, column)
                self.slots.append(label)
        body.addLayout(grid)
        self.summary = _label()
        body.addWidget(self.summary)
        actions = QHBoxLayout()
        self.copy_button = PushButton('复制配装', self.body)
        self.copy_button.clicked.connect(self._copy)
        self.starter = PushButton('改用初始器皿', self.body)
        self.starter.clicked.connect(lambda: self.requested.emit(self.style_id, not self.starter_only))
        self.explain = PushButton('展开依据与完整词条', self.body)
        self.explain.setCheckable(True)
        self.explain.toggled.connect(self._expanded)
        for button in (self.copy_button, self.starter, self.explain):
            actions.addWidget(button)
        actions.addStretch()
        body.addLayout(actions)
        self.details = _label()
        self.details.hide()
        body.addWidget(self.details)
        self.body.hide()
        layout.addWidget(self.body)
        layout.addStretch()

    def _rerun(self):
        if self.style_id and self.isVisible():
            self.requested.emit(self.style_id, self.starter_only)

    def _expanded(self, checked):
        self.explain.setText('收起依据与完整词条' if checked else '展开依据与完整词条')
        self.details.setVisible(checked)

    def _copy(self):
        if self.result is None:
            return
        try:
            copy_text(self.export)
            self.copy_button.setText('已复制')
        except (OSError, RuntimeError):
            self.copy_button.setText('请手动复制')
            self.explain.setChecked(True)

    def clear(self, message=None):
        if message is None:
            message = IDLE if self.hook.isHidden() else '请点击「追踪者 | 拳套减伤」重新计算。' + wylder.HOOK_HINT
        self.select(None, False)
        self.result = None
        self.body.hide()
        self.export = ''
        self.explain.setChecked(False)
        self.status.setText(message)
        self.copy_button.setText('复制配装')
        for label in (*self.slots, self.title, self.details, self.notice, self.summary):
            label.clear()

    def select(self, style, starter):
        self.style_id, self.starter_only = style, starter
        for key, button in self.buttons.items():
            button.setChecked(style == key)

    def failed(self, message):
        # The result card (including the scope switch) is hidden on failure.
        if self.starter_only:
            message = '初始器皿：' + message + ' 再选流派将重新比较全部器皿。'
            self.starter_only = False
        self.status.setText(message)

    def pending(self, busy):
        self.red.setEnabled(not busy)
        self.hook.setEnabled(not busy)
        self.stop.setVisible(busy)
        self.stop.setEnabled(busy)
        for button in self.buttons.values():
            button.setEnabled(not busy)

    def present(self, result, rows, *, starter):
        self.result = result
        is_wylder = 'resolved_hook' in result
        hero = '追踪者' if is_wylder else '无赖'
        urn = wylder.STARTER if is_wylder else STARTER
        self.select(wylder.STYLE if is_wylder else ('R07' if result['fist'] else 'R07_guard'), starter)
        style = self.buttons[self.style_id].text()
        if is_wylder:
            style += '　·　' + result['hook_label']
        red = '必带红安定' if result['require_red'] else ('选入红安定' if result['red'] else '未带红安定')
        if result['policy'] == 'force':
            red = '已存条件要求红安定和一条易伤'
        tier = '过渡方案' if result['warnings'] else '推荐配装'
        self.status.setText(f'{style}　·　{tier}　·　{red}')
        self.title.setText(result['vessel_name'])
        note = '行号对应本次「遗物管理」列表，不是游戏内编号。'
        if result['vessel'] != urn:
            note = '未读取器皿解锁状态。' + note
        self.notice.setText('\n'.join([*result['warnings'], note]))
        self.starter.setVisible(starter or result['vessel'] != urn)
        self.starter.setText('重新比较全部器皿' if starter else '改用初始器皿')
        names = {entry['id']: entry['name'] for entry in load_official_relics()}
        export = [self.status.text(), result['vessel_name'], self.notice.text()]
        palette = {'红': '#c66363', '黄': '#b79639', '绿': '#3d9c78', '蓝': '#4c87c5'}
        for i, item in enumerate(result['relics']):
            name, color = _short(item, names, hero), item['color']
            slot = '白槽放' + color if result['slot_colors'][i] == '*' else color + '槽'
            title = f"{i%3 + 1}　{slot}　·　第 {rows[item['id']]} 行"
            self.slots[i].setText(title + '\n' + name)
            self.slots[i].setStyleSheet('QLabel {border: 1px solid palette(mid); border-radius: 5px; '
                                        f'border-left: 4px solid {palette[color]};' + '}')
            if i in (0, 3):
                export.append('\n' + ('普通' if not i else '深夜') + '遗物（从左到右）')
            export.append(title + '　' + name)
            details = []
            for affix in item['affixes']:
                state = item['initial_effect_status'].get(affix)
                details.append(affix + (f'（{state}）' if state else ''))
            export.append('；'.join(details))
        negatives = '、'.join(f'{name} ×{n}' for name, n in result['downsides'].items())
        summary = defense_summary(result)
        self.summary.setText((f'负面词条：{negatives}\n' if negatives else '') + summary)
        self.export = '\n'.join([*export, self.summary.text()])
        self.details.setText(self._explain(result) + '\n\n' + self.export)
        self.body.show()

    @staticmethod
    def _explain(r):
        if 'resolved_hook' in r:
            source = '初始持有' if r['vessel'] == wylder.STARTER else r['obtain']
            policy = life.POLICIES['limit' if r['policy'] == 'free' else r['policy']]
            return '\n'.join(filter(None, [
                f'器皿来源：{source}' if source else '', wylder.HOOK_HINT,
                '自动模式只在更高档无法满足全部条件时降档。双钩指技艺次数 +1，出血指钩爪技艺附加出血。',
                '必须有虚血且拳头改池最先生效。改池仅增加拾取倾向，不要求击杀回大。',
                f"已保存条件：{r['manual_groups']} 个正向组，{r['exclusions']} 项排除。易伤：{policy}。"
                f"稳定等效血量下限 {r['stable_min']}，关键一击倒地率上限 {r['ko_max']}%。",
                '同档优先避开 E 级与未量化损耗，再比较收招后的一击和连续两击，最后看偏好分和物理输出。',
                '按 15 级基础血量 1120，逐击前低于 40% 时每条偏低减乘 0.84。弹飞减分触发与未触发。'
                '不预支回血、大教堂加成或随机免伤。虚血倍率仅作用于有效攻击的回复量。',
                '比较范围：同样的器皿范围和硬条件，不限钩爪档位。'
                + ('此档只有过渡方案，参照中也包括这类方案。' if r['warnings'] else '参照中不含过渡方案。'),
                f"同血量比例、同伤害类型与触发条件下，最不利时的承伤上限是该场景最佳值的 "
                f"{r['ratios'][0]:.2%}。这是模型对比，不是胜率。"
            ]))
        source = ('无赖追忆第 5 章' if r['vessel'] == "Raider's Chalice" else
                  '初始持有' if r['vessel'] == STARTER else r['obtain'])
        policy = life.POLICIES['limit' if r['policy'] == 'free' else r['policy']]
        parts = [f'器皿来源：{source}' if source else '',
                 '拳头改池首位生效，只增加拾取倾向。' if r['fist'] else
                 ('原武器池不变。' if not r['pool'] else '本套改变了武器池。'),
                 '必须有虚血（含 +1、+2），默认不要求击杀回大，也不为它额外加分。易伤合计最多一条。',
                 f"沿用此配对的 {r['manual_groups']} 个正向条件组、{r['exclusions']} 项排除。"
                 f"一键易伤限制：{policy}；稳定等效血量下限 {r['stable_min']}，关键一击倒地率上限 {r['ko_max']}%。",
                 '按 15 级基础血量 1200，比较反击收招后还能承受多强的一击或连续两次同类型、等强追击。'
                 '反击期间的锁血不会延续到收招后。每击前血量严格低于 40% 时，每条偏低减乘 0.84。',
                 '弹飞减按未触发、已生效或第一击弹飞后才生效分别比较，不保护触发它的那一击。',
                 f"命中降攻：{'有' if r['weak'] else '无'}。仅在技艺命中后 13 秒内对该目标按 ×0.87 估算，"
                 '同时比较未命中、已过期或换敌的情况。',
                 f"模拟技艺冷却 {r['cooldown']:.2f} 秒。技艺拳本身不回虚血；不预支后续攻击回血、大教堂加成或红安定免伤。",
                 f"在同一候选范围、相同剩余血量比例和触发条件下，最不利时的承伤上限为该场景最佳值的 "
                 f"{r['ratios'][0]:.2%}。这是模型对比，不是胜率。",
                 '优先避开 E 级与未量化的持续损耗、异常累积。生存并列再看偏好分和物理输出；仍相同则优先少改池、靠左生效。']
        return '\n'.join(filter(None, parts))
