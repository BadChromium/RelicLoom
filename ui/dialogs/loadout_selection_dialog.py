"""Independent, read-only recommendations for any number of saved pairs."""
import copy
import json
import sqlite3
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QVBoxLayout)

from core.loadout_selection import active_pairs, reservation_keys, selected_results
from ui.components.raider_panel import hook_picker, defense_summary
from ui.dialogs.loadout_goal_dialog import read_goals


NOTICE = '配装不会自动锁定遗物。整理前请在游戏中手动收藏要保留的遗物，并关闭设置中的「允许操作被收藏遗物」。'


def saved_scoring():
    """Missing keys use application defaults. Never rank using a corrupt settings file."""
    from core.relic_scoring import normalize_scoring
    from core.utils import get_user_data_path

    try:
        data = json.loads(Path(get_user_data_path('data/settings.json')).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError('settings.json 格式无效')
    scoring = data.get('scoring', {})
    if not isinstance(scoring, dict):
        raise ValueError('配装评分格式无效')
    try:
        normalized = normalize_scoring(scoring)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError('配装评分不是有效数值') from exc

    def check(values, defaults):
        if not isinstance(values, dict):
            raise ValueError('配装评分格式无效')
        for key in values.keys() & defaults.keys():
            value, expected = values[key], defaults[key]
            if isinstance(expected, dict):
                check(value, expected)
            elif type(value) is not type(expected) or value != expected:
                raise ValueError('配装评分无效：' + key)

    check(scoring, normalized)
    if scoring.get('negative_tiers', {}).keys() - normalized['negative_tiers'].keys():
        raise ValueError('无法识别负面词条的等级')
    return scoring


class SelectionWorker(QThread):
    completed = Signal(object)

    def __init__(self, parent, args, options):
        super().__init__(parent)
        self.args, self.options = args, options
        self.failure = ''

    def run(self):
        try:
            for entry in selected_results(*self.args, **self.options, cancelled=self.isInterruptionRequested):
                self.completed.emit(entry)
        except Exception as exc:
            self.failure = f'计算中断：{exc}'


def describe(entry, numbers):
    pair, result, label = entry
    lines = [f'{pair.name}　·　{label}']
    if not result:
        return lines[0]
    lines.append('器皿：' + result['vessel_name'] + '　·　库存序号为本地列表行号，不是游戏格位')
    if pair.specialist:
        red = '必带红安定' if result['require_red'] else ('选入红安定' if result['red'] else '未带红安定')
        if result['policy'] == 'force':
            red = '已存条件要求红安定和一条易伤'
        lines.append(red + '　·　' + defense_summary(result))
        if not pair.wylder:
            lines.append(f"收招后追击：最不利时的承伤上限为同场景最佳值的 {result['ratios'][0]:.2%}（不是胜率）。")
        lines.extend('注意：' + warning for warning in result['warnings'])
    else:
        lines.append(f"综合分 {result['score']}　场景倍率 ×{result['combat']['damage']:.4f}")
    for i, row in enumerate(result['relics']):
        mode = '普通' if i < 3 else '深夜'
        lines.append(f"\n{mode} {i % 3 + 1}　{row['color']}　库存 #{numbers[row['id']]}")
        initial = row.get('initial_effect_status', {})
        for name in row['affixes']:
            lines.append('  ' + name + (f'（{initial[name]}）' if name in initial else ''))
    return '\n'.join(lines)


class SelectionDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setModal(True)
        self.setWindowTitle('多流派配装')
        self.resize(940, 560)
        self.worker = None
        self._closing = False
        self.entries = []
        self.pairs = active_pairs(page.presets)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('每个流派独立选一套，遗物可跨套复用。按已保存的目标和必备条件计算，不使用单页临时修改。'))
        warning = QLabel(NOTICE)
        warning.setWordWrap(True)
        layout.addWidget(warning)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        left, right = QVBoxLayout(), QVBoxLayout()
        body.addLayout(left, 2)
        body.addLayout(right, 3)
        filters = QHBoxLayout()
        self.hero = QComboBox()
        self.hero.addItems(['全部角色', *dict.fromkeys(p.hero for p in self.pairs)])
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索流派')
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.hero)
        filters.addWidget(self.search, 1)
        left.addLayout(filters)
        self.choices = QListWidget()
        self.choices.setAlternatingRowColors(True)
        for pair in self.pairs:
            row = QListWidgetItem(pair.name, self.choices)
            row.setCheckState(Qt.Checked if pair.key == page._rule_key() else Qt.Unchecked)
            row.setToolTip(pair.name)
        left.addWidget(self.choices)
        actions = QHBoxLayout()
        self.select_button = QPushButton('全选当前列表')
        self.clear_button = QPushButton('清空全部')
        actions.addWidget(self.select_button)
        actions.addWidget(self.clear_button)
        left.addLayout(actions)
        options = QHBoxLayout()
        self.hook_label = QLabel('追踪者钩爪偏好')
        self.hook = hook_picker(self)
        self.hook_label.setBuddy(self.hook)
        self.hook.setCurrentIndex(self.hook.findData(page.raider.hook.currentData()))
        options.addWidget(self.hook_label)
        options.addWidget(self.hook, 1)
        left.addLayout(options)
        self.red = QCheckBox('一键减伤流派必带红安定')
        self.red.setChecked(page.raider.red.isChecked())
        left.addWidget(self.red)
        self.progress = QLabel()
        self.progress.setWordWrap(True)
        self.progress.setTextFormat(Qt.PlainText)
        right.addWidget(self.progress)
        self.results = QListWidget()
        right.addWidget(self.results, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText('点击一行结果查看六个槽位。只列出普通、深夜均启用的同名配对；混搭或单类请使用单流派配装。')
        right.addWidget(self.detail, 3)
        bottom = QHBoxLayout()
        self.status = QLabel()
        bottom.addWidget(self.status, 1)
        self.start_button = QPushButton('开始配装')
        self.stop_button = QPushButton('停止')
        self.copy_button = QPushButton('复制全部清单')
        self.reserve_button = QPushButton('加入仓库保护')
        self.reserve_button.setToolTip(
            '将已有方案合并到本次运行的仓库保护。按同模式、相同全部词条（含等级与负面）识别，'
            '不限颜色和顺序。仅跳过整理，不会自动收藏，不影响商店。退出软件后失效。')
        close = QPushButton('关闭')
        for button in (self.start_button, self.stop_button, self.copy_button, self.reserve_button, close):
            bottom.addWidget(button)
        layout.addLayout(bottom)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.hero.currentIndexChanged.connect(self._filter)
        self.search.textChanged.connect(self._filter)
        self.select_button.clicked.connect(lambda: self._select(True))
        self.clear_button.clicked.connect(lambda: self._select(False))
        self.choices.itemChanged.connect(self._reset)
        self.red.toggled.connect(self._reset)
        self.hook.currentIndexChanged.connect(self._reset)
        self.results.currentRowChanged.connect(self._show_detail)
        self.start_button.clicked.connect(self._start)
        self.stop_button.clicked.connect(self._stop)
        self.copy_button.clicked.connect(self._copy)
        self.reserve_button.clicked.connect(self._reserve)
        close.clicked.connect(self.reject)
        self._reset()

    def _filter(self):
        text = self.search.text().strip().casefold()
        for i, pair in enumerate(self.pairs):
            visible = self.hero.currentIndex() == 0 or self.hero.currentText() == pair.hero
            self.choices.item(i).setHidden(not visible or text not in pair.name.casefold())

    def _select(self, checked):
        self.choices.blockSignals(True)
        for i in range(len(self.pairs)):
            row = self.choices.item(i)
            if not checked or not row.isHidden():
                row.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.choices.blockSignals(False)
        self._reset()

    def selected(self):
        return [p for i, p in enumerate(self.pairs) if self.choices.item(i).checkState() == Qt.Checked]

    def _controls(self):
        idle = self.worker is None
        for widget in (self.choices, self.select_button, self.clear_button):
            widget.setEnabled(idle)
        chosen = self.selected()
        self.red.setEnabled(idle and any(p.specialist for p in chosen))
        self.hook.setVisible(any(p.wylder for p in chosen))
        self.hook_label.setVisible(not self.hook.isHidden())
        self.hook.setEnabled(idle)
        self.start_button.setEnabled(idle and bool(chosen))
        self.stop_button.setEnabled(not idle)
        self.copy_button.setEnabled(idle and bool(self.entries))
        self.reserve_button.setEnabled(idle and any(s for _, s, _ in self.entries)
                                       and hasattr(self.page.window(), 'repo_page'))
        self.status.setText(f'已选 {len(chosen)} / {len(self.pairs)} 个流派（含隐藏项）')

    def _reset(self):
        self.entries.clear()
        self.results.clear()
        self.detail.clear()
        self.progress.setText('勾选需要的流派，可跨角色选择。无赖减伤和追踪者拳套减伤使用专用推荐。')
        self._controls()

    def _settings(self):
        path = self.page.rules_path
        rules = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        if not isinstance(rules, dict):
            raise ValueError('optimizer_rules.json 格式无效')
        return (rules, read_goals(self.page.goal_path), saved_scoring(),
                self.page.presets.normal_dedicated, self.page.presets.deepnight_whitelist_dedicated,
                self.page.presets.normal_general, self.page.presets.deepnight_general,
                self.red.isChecked(), self.hook.currentData())

    def _start(self):
        if self.worker or not self.selected():
            return
        self._reset()
        page = self.page
        if not page._refresh_loadout_inventory() or not page.items:
            self.progress.setText('请先关闭此窗口并刷新库存。')
            return
        try:
            self.settings = copy.deepcopy(self._settings())
        except (OSError, ValueError) as exc:
            self.progress.setText(f'读取配装设置失败：{exc}')
            return
        rules, goals, scoring = self.settings[:3]
        self.snapshot = copy.deepcopy(page.items)
        self.numbers = {r['id']: i for i, r in enumerate(self.snapshot, 1)}
        args = (self.selected(), self.snapshot, page.vessels, copy.deepcopy(page.presets), scoring, rules, goals)
        options = dict(require_red=self.red.isChecked(), min_ratio=page.ratio.value()/100,
                       wylder_hook=self.hook.currentData())
        self.worker = SelectionWorker(self, args, options)
        self.worker.completed.connect(self._record)
        self.worker.finished.connect(self._finished)
        self._controls()
        self._next()
        self.worker.start()

    def _next(self):
        done = len(self.entries)
        pairs = self.worker.args[0]
        if done < len(pairs):
            self.progress.setText(f'正在计算 {done+1}/{len(pairs)}：{pairs[done].name}')

    @Slot(object)
    def _record(self, entry):
        self.entries.append(entry)
        pair, result, label = entry
        row = QListWidgetItem(pair.name + '　·　' + (label if result else '未得出方案'), self.results)
        row.setToolTip(label)
        if self.results.count() == 1:
            self.results.setCurrentRow(0)
        self._next()

    def _show_detail(self, index):
        if 0 <= index < len(self.entries):
            self.detail.setPlainText(describe(self.entries[index], self.numbers))

    def _current(self):
        try:
            if self.page.inventory.list_owned() == self.snapshot and self._settings() == self.settings:
                return True
        except (OSError, ValueError, sqlite3.Error):
            pass
        self._reset()
        self.progress.setText('库存或已保存的条件已变化或无法读取，旧结果已清除。请刷新后重新计算。')
        return False

    def report(self):
        return '\n\n'.join([NOTICE, *(describe(e, self.numbers) for e in self.entries)])

    def _copy(self):
        if self.entries and self.worker is None and self._current():
            QApplication.clipboard().setText(self.report())
            self.progress.setText('已复制当前清单。' + self.progress.text().removeprefix('已复制当前清单。'))

    def _reserve(self):
        if self.worker is not None or not self.entries or not self._current():
            return
        repo = self.page.window().repo_page
        try:
            keys = reservation_keys(self.entries, self.snapshot)
            added = repo.add_reservations(keys)
        except ValueError as exc:
            self.progress.setText(str(exc))
            return
        count = sum(solution is not None for _, solution, _ in self.entries)
        self.progress.setText(
            f'已加入 {count}/{len(self.selected())} 套，新增 {added} 组，本次运行共保护 {len(repo.reservations)} 组。'
            '仅限仓库，退出后失效。')

    def _stop(self):
        if self.worker:
            self.worker.requestInterruption()
            self.progress.setText('正在停止…')
            self.stop_button.setEnabled(False)

    @Slot()
    def _finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        if self._closing:
            super().reject()
            return
        if not self._current():
            return
        self._controls()
        done = len(self.entries)
        total = len(worker.args[0])
        found = sum(s is not None for _, s, _ in self.entries)
        state = worker.failure or ('已停止' if done < total else '已完成')
        self.progress.setText(f'{state}　已计算 {done}/{total}，有方案 {found}，未得出方案 {done-found}。')

    def reject(self):
        if self.worker is not None:
            self._closing = True
            self._stop()
            return
        super().reject()
