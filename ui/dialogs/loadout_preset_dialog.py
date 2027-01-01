"""新建当前角色的普通、深夜配装评分。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout
from qfluentwidgets import CheckBox, LineEdit, PrimaryPushButton, PushButton

from ui.dialogs.preset_character_dialog import next_preset_title


class LoadoutPresetDialog(QDialog):
    def __init__(self, presets, hero, normal_id, deep_id, parent=None):
        super().__init__(parent)
        self.setWindowTitle('新建流派')
        self.setMinimumWidth(440)
        self.setStyleSheet('QDialog { background: palette(window); }')
        self.presets, self.hero = presets, hero
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(QLabel(f'{hero} · 同时创建普通和深夜流派'))
        self.title_input = LineEdit()
        self.title_input.setPlaceholderText('输入流派名称，不需要填写角色名')
        normal = presets.get_dedicated_presets('normal')
        deep = presets.get_dedicated_presets('deepnight')
        self.title_input.setText(next_preset_title(hero, {**normal, **deep}))
        self.title_input.selectAll()
        layout.addWidget(self.title_input)
        self.error = QLabel()
        self.error.setStyleSheet('color: #c65032;')
        layout.addWidget(self.error)
        self.copy_scores = CheckBox('复制当前所选流派的评分')
        self.copy_scores.setEnabled(normal_id in normal or deep_id in deep)
        layout.addWidget(self.copy_scores)
        for caption, records, pid in (('普通', normal, normal_id), ('深夜', deep, deep_id)):
            source = records[pid]['name'] if pid in records else '仅继承通用评分'
            label = QLabel()
            label.setTextFormat(Qt.PlainText)
            label.setText(f'{caption}：{source}')
            label.setWordWrap(True)
            label.setEnabled(False)
            self.copy_scores.toggled.connect(label.setEnabled)
            layout.addWidget(label)
        note = QLabel('不勾选时仅继承通用评分。新流派不复制必备条件。\n创建后可分别点击“编辑评分”，不影响商店或仓库。')
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = PushButton('取消')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.confirm = PrimaryPushButton('创建')
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(self.accept)
        buttons.addWidget(self.confirm)
        layout.addLayout(buttons)
        self.title_input.textChanged.connect(self._validate)
        self._validate()

    def _validate(self):
        try:
            self.presets.checked_loadout_name(self.hero, self.title_input.text())
        except ValueError as exc:
            self.error.setText(str(exc))
        else:
            self.error.clear()
        self.error.setVisible(bool(self.error.text()))
        self.confirm.setEnabled(not self.error.text())
