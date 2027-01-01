"""设置页面"""

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QLineEdit, QCheckBox, QGroupBox, QPushButton, QFileDialog,
                               QScrollArea, QSpinBox, QComboBox, QMessageBox, QDialog, QPlainTextEdit)
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont
from qfluentwidgets import (CardWidget, SwitchButton, LineEdit,
                           PrimaryPushButton, PushButton, InfoBar, InfoBarPosition)
import os
from datetime import datetime
from core.game_start import detect_game, executable
from core.repository_navigation import NavigationError
from core.save_manager import SaveManager
from core.utils.storage import write_json
from ui.task_guard import load_settings_file, write_failed
from core.utils import get_user_data_path, get_resource_path
from core.relic_scoring import normalize_scoring
from ui.score_grades import POSITIVE_GRADES, NEGATIVE_GRADES



class SettingsPage(QWidget):
    """设置页面"""

    # 信号
    settings_changed = Signal(dict)  # 设置变更信号
    steam_path_changed = Signal(str)  # Steam路径变更信号

    def __init__(self):
        super().__init__()
        self.setObjectName("SettingsPage")

        # 设置文件路径
        self.settings_file = get_user_data_path("data/settings.json")
        self.settings = self._load_settings()
        self.scoring_config = normalize_scoring(self.settings.get("scoring"))

        self._init_ui()


    def _init_ui(self):
        """初始化UI"""
        # 外层布局
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)

        # 可滚动区域
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.NoFrame)
        outer_layout.addWidget(scroll_area)

        # 滚动内容容器
        scroll_content = QWidget()
        layout = QVBoxLayout(scroll_content)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(16)

        # 标题
        title = QLabel("设置")
        title.setStyleSheet("font-size: 24pt; font-weight: bold;")
        layout.addWidget(title)

        # 通用设置
        general_group = self._create_general_settings()
        layout.addWidget(general_group)

        layout.addWidget(self._create_pair_settings())

        # 仓库清理设置
        repo_group = self._create_repo_settings()
        layout.addWidget(repo_group)

        # 商店筛选设置
        shop_group = self._create_shop_settings()
        layout.addWidget(shop_group)

        layout.addWidget(self._create_scoring_settings())
        layout.addWidget(self._create_save_settings())

        # 开发者设置默认显示
        self.developer_card = self._create_developer_settings()
        layout.addWidget(self.developer_card)

        layout.addStretch()
        scroll_area.setWidget(scroll_content)

    def _create_general_settings(self) -> CardWidget:
        """创建通用设置组"""
        card = CardWidget()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(12)

        # 标题
        title = QLabel("通用设置")
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        card_layout.addWidget(title)

        # 预设配置管理
        preset_layout = QHBoxLayout()
        preset_label = QLabel("预设配置管理:")
        preset_label.setFixedWidth(150)
        self.preset_target_combo = QComboBox()
        self.preset_target_combo.setMinimumWidth(150)
        self.split_presets_btn = PushButton("拆分预设")
        self.split_presets_btn.clicked.connect(self._ask_split_presets)
        self.export_btn = PushButton("导出预设")
        self.export_btn.setFixedWidth(120)
        self.export_btn.clicked.connect(self._export_presets)
        self.import_btn = PushButton("导入预设")
        self.import_btn.setFixedWidth(120)
        self.import_btn.clicked.connect(self._import_presets)
        preset_layout.addWidget(preset_label)
        preset_layout.addWidget(self.preset_target_combo)
        preset_layout.addWidget(self.split_presets_btn)
        preset_layout.addWidget(self.export_btn)
        preset_layout.addWidget(self.import_btn)
        preset_layout.addStretch()
        card_layout.addLayout(preset_layout)

        # 说明文本
        self.preset_desc = QLabel()
        self.preset_desc.setWordWrap(True)
        self.preset_desc.setFont(QFont("Segoe UI", 8))
        self.preset_desc.setStyleSheet("color: gray;")
        card_layout.addWidget(self.preset_desc)
        self.set_separate_presets(True)

        # Steam安装目录
        steam_layout = QHBoxLayout()
        steam_label = QLabel("Steam安装目录:")
        steam_label.setFixedWidth(150)
        self.steam_path_input = LineEdit()
        self.steam_path_input.setText(self.settings.get("steam_path", ""))
        self.steam_path_input.setPlaceholderText("留空自动检测 Steam 安装目录")
        self.steam_path_input.editingFinished.connect(self._finish_steam_path)
        steam_layout.addWidget(steam_label)
        steam_layout.addWidget(self.steam_path_input)

        self.steam_browse_btn = PushButton("浏览")
        self.steam_browse_btn.setFixedWidth(80)
        self.steam_browse_btn.clicked.connect(self._browse_steam_path)
        steam_layout.addWidget(self.steam_browse_btn)
        card_layout.addLayout(steam_layout)

        steam_desc = QLabel("用于读取 Steam 用户和查找游戏库。留空时自动检测 Steam 安装目录。")
        steam_desc.setFont(QFont("Segoe UI", 8))
        steam_desc.setStyleSheet("color: gray;")
        card_layout.addWidget(steam_desc)

        launch_layout = QHBoxLayout()
        launch_label = QLabel("游戏程序:")
        launch_label.setFixedWidth(150)
        launch_layout.addWidget(launch_label)
        self.game_path_input = LineEdit()
        self.game_path_input.setReadOnly(True)
        self.game_path_input.setPlaceholderText("未找到唯一安装，请选择本机 nightreign.exe")
        self._show_game_path(self.settings.get('game_executable', ''))
        launch_layout.addWidget(self.game_path_input, 1)
        self.game_detect_btn = PushButton("自动检测")
        self.game_detect_btn.clicked.connect(self._detect_game)
        launch_layout.addWidget(self.game_detect_btn)
        self.game_browse_btn = PushButton("选择游戏")
        self.game_browse_btn.clicked.connect(self._browse_game)
        launch_layout.addWidget(self.game_browse_btn)
        card_layout.addLayout(launch_layout)
        hint = QLabel("开始清理或购买时会切到已运行的游戏；未运行则直接启动游戏，确认脱机模式后继续最近的存档。"
                      "仅支持前台操作，请保持游戏无遮挡。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        card_layout.addWidget(hint)
        return card

    def _show_game_path(self, path):
        self.game_path_input.setText(str(path or ''))
        self.game_path_input.setToolTip(self.game_path_input.text())
        self.game_path_input.setCursorPosition(0)

    def _detect_game(self):
        path = detect_game(self.steam_path_input.text())
        if not path:
            InfoBar.warning('未找到唯一安装', '请检查 Steam 目录，或手动选择 nightreign.exe。', parent=self)
            return
        self._show_game_path(path)
        self._auto_save_settings()

    def _browse_game(self):
        selected, _ = QFileDialog.getOpenFileName(self, '选择游戏', self.game_path_input.text(),
                                                   'NIGHTREIGN (nightreign.exe)')
        if not selected:
            return
        try:
            path = executable(selected)
        except (OSError, NavigationError) as exc:
            InfoBar.error('游戏路径无效', str(exc), parent=self)
            return
        self._show_game_path(path)
        self._auto_save_settings()

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_grade_display()

    def _refresh_grade_display(self):
        # 仅旧版分级库有可供对照的卡片等级，独立筛选库不使用这个开关。
        window = self.window()
        managers = (getattr(window, 'shop_preset_manager', None),
                    getattr(window, 'repo_preset_manager', None))
        visible = not all(getattr(m, 'screening_only', False) is True for m in managers)
        self.grade_display_label.setVisible(visible)
        self.scoring_switch.setVisible(visible)

    def _create_scoring_settings(self) -> CardWidget:
        card = CardWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        title = QLabel("配装评分")
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        layout.addWidget(title)

        enabled_row = QHBoxLayout()
        self.grade_display_label = QLabel("在旧版分级预设卡片上显示配装等级（仅供对照）")
        enabled_row.addWidget(self.grade_display_label)
        self.scoring_switch = SwitchButton()
        self.scoring_switch.setChecked(self.scoring_config["enabled"])
        self.scoring_switch.checkedChanged.connect(self._auto_save_settings)
        enabled_row.addWidget(self.scoring_switch)
        enabled_row.addStretch()
        layout.addLayout(enabled_row)
        layout.addWidget(QLabel("配装分数不改变自动筛选。商店、仓库按原生正面词条数、必须组与黑名单例外判定。"))

        self.score_inputs = {}
        positive_labels = tuple(("positive", *grade) for grade in POSITIVE_GRADES)
        negative_labels = tuple(("negative", *grade) for grade in NEGATIVE_GRADES)
        for mode, display in (("normal", "普通遗物"), ("deepnight", "深夜遗物")):
            layout.addWidget(QLabel(display))
            labels = positive_labels + (negative_labels if mode == "deepnight" else ())
            for sign, key, label in labels:
                row = QHBoxLayout()
                row.addWidget(QLabel(label))
                field = QSpinBox()
                field.setRange(-999, 999)
                field.setValue(self.scoring_config[mode][sign][key])
                field.valueChanged.connect(self._auto_save_settings)
                row.addWidget(field)
                row.addStretch()
                layout.addLayout(row)
                self.score_inputs[(mode, sign, key)] = field

        layout.addWidget(QLabel("负面等级分数同时适用于普通、深夜预设中被设为负面的正面词条。"))
        layout.addWidget(QLabel("深夜负面词条等级（选择词条后修改）"))
        neg_row = QHBoxLayout()
        self.negative_combo = QComboBox()
        try:
            with open(get_resource_path("data/deepnight_neg.txt"), encoding="utf-8") as handle:
                for line in handle:
                    name = line.strip()
                    if name:
                        self.negative_combo.addItem(name)
        except OSError:
            pass
        self.negative_combo.currentIndexChanged.connect(self._show_negative_tier)
        neg_row.addWidget(self.negative_combo)
        self.negative_tier_combo = QComboBox()
        for tier, label in NEGATIVE_GRADES:
            self.negative_tier_combo.addItem(label, tier)
        self.negative_tier_combo.currentIndexChanged.connect(self._change_negative_tier)
        neg_row.addWidget(self.negative_tier_combo)
        layout.addLayout(neg_row)
        self._show_negative_tier()

        return card

    def _show_negative_tier(self, *_):
        name = self.negative_combo.currentText()
        tier = self.scoring_config["negative_tiers"].get(name, "negligible")
        self.negative_tier_combo.blockSignals(True)
        self.negative_tier_combo.setCurrentIndex(max(0, self.negative_tier_combo.findData(tier)))
        self.negative_tier_combo.blockSignals(False)

    def _change_negative_tier(self, *_):
        name = self.negative_combo.currentText()
        if name:
            self.scoring_config["negative_tiers"][name] = self.negative_tier_combo.currentData()
            self._auto_save_settings()

    def _collect_scoring(self):
        result = normalize_scoring(self.scoring_config)
        result["enabled"] = self.scoring_switch.isChecked()
        for (mode, sign, key), field in self.score_inputs.items():
            result[mode][sign][key] = field.value()
        return normalize_scoring(result)

    def _set_scoring_ui(self, value):
        self.scoring_config = normalize_scoring(value)
        self.scoring_switch.blockSignals(True)
        self.scoring_switch.setChecked(self.scoring_config["enabled"])
        self.scoring_switch.blockSignals(False)
        for (mode, sign, key), field in self.score_inputs.items():
            field.blockSignals(True)
            field.setValue(self.scoring_config[mode][sign][key])
            field.blockSignals(False)
        self._show_negative_tier()

    def _create_pair_settings(self):
        card = CardWidget()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        row = QHBoxLayout()
        title = QLabel('角色组合保底')
        title.setStyleSheet('font-size: 16pt; font-weight: bold;')
        row.addWidget(title)
        self.protect_pairs_switch = SwitchButton()
        self.protect_pairs_switch.setChecked(self.settings.get('protect_role_pairs') is not False)
        self.protect_pairs_switch.checkedChanged.connect(self._auto_save_settings)
        row.addWidget(self.protect_pairs_switch)
        row.addStretch()
        self.pairs_button = PushButton('查看保底组合')
        self.pairs_button.clicked.connect(self._show_pairs)
        row.addWidget(self.pairs_button)
        layout.addLayout(row)
        note = QLabel('仓库和商店共用。未达预设要求时，同一件遗物命中保底组合就不卖、不取消收藏。'
                      '保底不会增加合格数，也不会自动收藏。关闭后仍执行原有预设和识别保护。')
        note.setWordWrap(True)
        layout.addWidget(note)
        return card

    def _show_pairs(self):
        from core.retention import RULES
        dialog = QDialog(self)
        dialog.setWindowTitle('角色组合保底 · 仓库与商店')
        dialog.resize(760, 520)
        layout = QVBoxLayout(dialog)
        filters = QHBoxLayout()
        hero = QComboBox()
        hero.addItems(['全部角色', *dict.fromkeys(rule.hero for rule in RULES)])
        filters.addWidget(hero)
        count = QLabel()
        filters.addWidget(count)
        filters.addStretch()
        layout.addLayout(filters)
        help_text = QLabel('同一件遗物要同时具备角色词条和下列任一搭配，等级须相符。'
                           '不要求启用对应流派。仍遵守当前黑名单，只有明确写出的组合例外。')
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        layout.addWidget(text, 1)

        def show_rules():
            lines, total = [], 0
            for rule in RULES:
                if hero.currentIndex() and hero.currentText() != rule.hero:
                    continue
                mode = '普通' if rule.mode == 'normal' else '深夜'
                lines.append(f'{mode} · {rule.title}　{rule.anchor}')
                lines.append('搭配：' + '　或　'.join(rule.partners))
                for name in rule.partners:
                    exception = rule.exception_for(name)
                    if exception:
                        lines.append(f'仅搭配「{name}」时可豁免「{exception}」，其他黑名单仍生效。')
                lines.append('')
                total += len(rule.partners)
            count.setText(f'{total} 种搭配')
            text.setPlainText('\n'.join(lines))

        hero.currentIndexChanged.connect(show_rules)
        show_rules()
        close = PushButton('关闭')
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignRight)
        dialog.exec()
        dialog.deleteLater()

    def _create_repo_settings(self) -> CardWidget:
        """创建仓库清理设置组"""
        card = CardWidget()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(12)

        # 标题
        title = QLabel("仓库清理设置")
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        card_layout.addWidget(title)

        # 是否允许对被收藏遗物操作
        favorited_layout = QHBoxLayout()
        favorited_label = QLabel("允许操作被收藏遗物:")
        favorited_label.setFixedWidth(150)
        self.allow_favorited_switch = SwitchButton()
        self.allow_favorited_switch.setChecked(self.settings.get("allow_operate_favorited", False))
        self.allow_favorited_switch.checkedChanged.connect(self._auto_save_settings)
        favorited_layout.addWidget(favorited_label)
        favorited_layout.addWidget(self.allow_favorited_switch)
        favorited_layout.addStretch()
        card_layout.addLayout(favorited_layout)

        # 三有效模式
        valid_layout = QHBoxLayout()
        valid_label = QLabel("三有效模式:")
        valid_label.setFixedWidth(150)
        self.require_double_switch = SwitchButton()
        self.require_double_switch.setChecked(not self.settings.get("require_double_valid", True))
        self.require_double_switch.checkedChanged.connect(self._auto_save_settings)
        valid_layout.addWidget(valid_label)
        valid_layout.addWidget(self.require_double_switch)
        valid_layout.addStretch()

        # 说明文本
        valid_desc = QLabel("开启: 3条词条匹配才合格 | 关闭: 2条词条匹配即合格")
        valid_desc.setFont(QFont("Segoe UI", 8))
        valid_desc.setStyleSheet("color: gray;")
        card_layout.addLayout(valid_layout)
        card_layout.addWidget(valid_desc)

        return card

    def _create_shop_settings(self) -> CardWidget:
        """创建商店筛选设置组"""
        card = CardWidget()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(12)

        # 标题
        title = QLabel("商店筛选设置")
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        card_layout.addWidget(title)

        # 三有效模式
        shop_valid_layout = QHBoxLayout()
        shop_valid_label = QLabel("三有效模式:")
        shop_valid_label.setFixedWidth(150)
        self.shop_require_double_switch = SwitchButton()
        self.shop_require_double_switch.setChecked(not self.settings.get("shop_require_double_valid", True))
        self.shop_require_double_switch.checkedChanged.connect(self._auto_save_settings)
        shop_valid_layout.addWidget(shop_valid_label)
        shop_valid_layout.addWidget(self.shop_require_double_switch)
        shop_valid_layout.addStretch()

        # 说明文本
        shop_valid_desc = QLabel("开启: 3条词条匹配才合格 | 关闭: 2条词条匹配即合格")
        shop_valid_desc.setFont(QFont("Segoe UI", 8))
        shop_valid_desc.setStyleSheet("color: gray;")
        card_layout.addLayout(shop_valid_layout)
        card_layout.addWidget(shop_valid_desc)

        perfect_layout = QHBoxLayout()
        perfect_layout.addWidget(QLabel("发现完美遗物时停止"))
        self.shop_stop_on_perfect_switch = SwitchButton()
        self.shop_stop_on_perfect_switch.setChecked(self.settings.get("shop_stop_on_perfect_relic", False))
        self.shop_stop_on_perfect_switch.checkedChanged.connect(self._auto_save_settings)
        perfect_layout.addWidget(self.shop_stop_on_perfect_switch)
        perfect_layout.addStretch()
        card_layout.addLayout(perfect_layout)
        perfect_desc = QLabel("专用预设匹配至少3条有效词条且识别结果无不确定项时，保留当前遗物并停止购买")
        perfect_desc.setFont(QFont("Segoe UI", 8))
        perfect_desc.setStyleSheet("color: gray;")
        perfect_desc.setWordWrap(True)
        card_layout.addWidget(perfect_desc)

        # 根据合格遗物数量停止（SL模式）
        sl_mode_layout = QHBoxLayout()
        sl_mode_label = QLabel("根据合格遗物数量停止:")
        sl_mode_label.setFixedWidth(180)
        self.sl_mode_switch = SwitchButton()
        self.sl_mode_switch.setChecked(self.settings.get("sl_mode_enabled", False))
        self.sl_mode_switch.checkedChanged.connect(self._auto_save_settings)
        sl_mode_layout.addWidget(sl_mode_label)
        sl_mode_layout.addWidget(self.sl_mode_switch)
        sl_mode_layout.addStretch()
        card_layout.addLayout(sl_mode_layout)

        sl_mode_desc = QLabel("开启后商店筛选的「停止暗痕」将替换为「停止合格遗物数量」，\n"
                             "暗痕不足时自动回档继续购买；若有保底或识别不确定的遗物，则停止购买，不自动回档。")
        sl_mode_desc.setFont(QFont("Segoe UI", 8))
        sl_mode_desc.setStyleSheet("color: gray;")
        sl_mode_desc.setWordWrap(True)
        card_layout.addWidget(sl_mode_desc)

        return card

    def _create_developer_settings(self) -> CardWidget:
        """创建开发者设置组"""
        card = CardWidget()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(12)

        # 标题
        title = QLabel("🔧 开发者设置")
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        card_layout.addWidget(title)

        hint = QLabel("以下为高级选项，修改前请确保了解其作用")
        hint.setFont(QFont("Segoe UI", 8))
        hint.setStyleSheet("color: #e67e22;")
        card_layout.addWidget(hint)

        debug_title = QLabel("运行调试")
        debug_title.setStyleSheet("font-size: 11pt; font-weight: 600;")
        card_layout.addWidget(debug_title)

        screenshot_row = QHBoxLayout()
        screenshot_row.addWidget(QLabel("异常停止时保存游戏截图："))
        self.error_screenshot_switch = SwitchButton()
        self.error_screenshot_switch.setChecked(self.settings.get("error_screenshot", True) is True)
        self.error_screenshot_switch.checkedChanged.connect(self._auto_save_settings)
        screenshot_row.addWidget(self.error_screenshot_switch)
        screenshot_row.addStretch()
        card_layout.addLayout(screenshot_row)
        screenshot_desc = QLabel(
            "仓库清理或商店筛选异常停止时，默认保存诊断日志和最多三张游戏截图。仅保存在本机，可从「日志」导出诊断包。"
            "分享前请检查昵称、叠加窗口和自定义预设名。关闭后仅保存日志；下次任务生效，与下方 OCR 调试模式独立。")
        screenshot_desc.setWordWrap(True)
        screenshot_desc.setFont(QFont("Segoe UI", 8))
        screenshot_desc.setStyleSheet("color: gray;")
        card_layout.addWidget(screenshot_desc)

        navigation_layout = QHBoxLayout()
        navigation_layout.addWidget(QLabel("仓库清理实验识别:"))
        self.navigation_experiment_switch = SwitchButton()
        self.navigation_experiment_switch.setChecked(self.settings.get("experimental_repo_navigation", True))
        self.navigation_experiment_switch.checkedChanged.connect(self._auto_save_settings)
        navigation_layout.addWidget(self.navigation_experiment_switch)
        navigation_layout.addStretch()
        card_layout.addLayout(navigation_layout)
        navigation_desc = QLabel("默认开启。使用测试版光标检测、局部词条变化判断，并在补拍前等待150毫秒；下次开始仓库清理时生效。")
        navigation_desc.setWordWrap(True)
        navigation_desc.setFont(QFont("Segoe UI", 8))
        navigation_desc.setStyleSheet("color: gray;")
        card_layout.addWidget(navigation_desc)

        relative_layout = QHBoxLayout()
        relative_layout.addWidget(QLabel("实验：相对亮度识别:"))
        self.relative_brightness_switch = SwitchButton()
        self.relative_brightness_switch.setChecked(self.settings.get("experimental_relative_brightness", False))
        self.relative_brightness_switch.checkedChanged.connect(self._auto_save_settings)
        relative_layout.addWidget(self.relative_brightness_switch)
        relative_layout.addStretch()
        card_layout.addLayout(relative_layout)
        relative_desc = QLabel("默认关闭。以勾号与框内背景的亮度差判断筛选框，适用于空框偏亮导致筛选失败的情况。商店与仓库共用此设置；当前商店流程不检测筛选框。下次启动任务时生效，不改变词条OCR与遗物状态检测。")
        relative_desc.setWordWrap(True)
        relative_desc.setFont(QFont("Segoe UI", 8))
        relative_desc.setStyleSheet("color: gray;")
        card_layout.addWidget(relative_desc)

        # OCR 调试模式
        ocr_debug_layout = QHBoxLayout()
        ocr_debug_label = QLabel("OCR调试模式:")
        ocr_debug_label.setFixedWidth(150)
        self.ocr_debug_switch = SwitchButton()
        self.ocr_debug_switch.setChecked(self.settings.get("ocr_debug", False))
        self.ocr_debug_switch.checkedChanged.connect(self._auto_save_settings)
        ocr_debug_layout.addWidget(ocr_debug_label)
        ocr_debug_layout.addWidget(self.ocr_debug_switch)
        ocr_debug_layout.addStretch()
        card_layout.addLayout(ocr_debug_layout)

        ocr_debug_desc = QLabel(
            "开启后，仓库清理与商店购买在执行词条OCR时保存完整窗口及六行截图、原始识别、"
            "纠错调用与阈值、词条库候选和最终预设匹配结果；识别失败也会记录，未进入OCR的遗物不会记录。"
            "默认保存到debug_ocr/collections，每次启动清理或购买时单独建目录。"
            "若设置NRRELIC_OCR_DIAGNOSTICS=1，关闭本开关仍会采集。")
        ocr_debug_desc.setFont(QFont("Segoe UI", 8))
        ocr_debug_desc.setStyleSheet("color: gray;")
        ocr_debug_desc.setWordWrap(True)
        card_layout.addWidget(ocr_debug_desc)

        # 商店耗时调试模式：与 OCR 采集开关集中管理，彼此独立。
        timing_debug_layout = QHBoxLayout()
        timing_debug_label = QLabel("耗时调试模式:")
        timing_debug_label.setFixedWidth(150)
        self.timing_debug_switch = SwitchButton()
        self.timing_debug_switch.setChecked(self.settings.get("timing_debug", False))
        self.timing_debug_switch.checkedChanged.connect(self._auto_save_settings)
        timing_debug_layout.addWidget(timing_debug_label)
        timing_debug_layout.addWidget(self.timing_debug_switch)
        timing_debug_layout.addStretch()
        card_layout.addLayout(timing_debug_layout)

        timing_debug_desc = QLabel(
            "开启后，商店筛选每轮十连输出一次各步骤耗时汇总；中途停止时输出已执行部分。"
            "包含购买、截图、OCR、匹配、调试采集、结果处理、筛选按键和确认；与 OCR 调试模式独立。")
        timing_debug_desc.setFont(QFont("Segoe UI", 8))
        timing_debug_desc.setStyleSheet("color: gray;")
        timing_debug_desc.setWordWrap(True)
        card_layout.addWidget(timing_debug_desc)

        # 模板匹配阈值
        threshold_layout = QHBoxLayout()
        threshold_label = QLabel("模板匹配阈值:")
        threshold_label.setFixedWidth(150)
        self.threshold_input = LineEdit()
        self.threshold_input.setText(str(self.settings.get("template_threshold", 0.7)))
        self.threshold_input.setFixedWidth(80)
        self.threshold_input.textChanged.connect(self._auto_save_settings)
        threshold_layout.addWidget(threshold_label)
        threshold_layout.addWidget(self.threshold_input)
        threshold_layout.addStretch()
        card_layout.addLayout(threshold_layout)

        threshold_desc = QLabel("商店模板匹配的置信度阈值（0.0-1.0），默认0.7")
        threshold_desc.setFont(QFont("Segoe UI", 8))
        threshold_desc.setStyleSheet("color: gray;")
        card_layout.addWidget(threshold_desc)


        return card


    def set_separate_presets(self, separate, *, independent_loadout=False):
        self.independent_loadout = independent_loadout
        self.preset_target_combo.clear()
        self.split_presets_btn.setVisible(not separate)
        if separate:
            self.preset_target_combo.addItem("商店筛选", "shop")
            self.preset_target_combo.addItem("仓库清理", "repo")
            self.preset_desc.setText("两个用途各自保存。配装使用仓库预设。导入只覆盖所选用途，不改变全局评分。")
        else:
            self.preset_target_combo.addItem("商店和仓库共享", "shared")
            self.preset_desc.setText("当前商店和仓库共用预设，可将当前配置拆分为两份独立副本。")

        if independent_loadout:
            self.preset_target_combo.addItem("配装评分", "loadout")
            self.preset_desc.setText("配装评分与自动筛选分别保存。导入只更改所选预设，评分权重保持不变。")

    def _ask_split_presets(self):
        if QMessageBox.question(
                self, "拆分预设", "将当前共享预设分别复制到商店和仓库，保留原文件。\n"
                "拆分后两页的修改不再同步，已有的独立配装库不变。此操作不能在界面中撤销。是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.window()._split_presets()
        except OSError as exc:
            write_failed(self, exc)
        except ValueError as exc:
            self._preset_error("拆分失败", str(exc))
        else:
            self._preset_success("拆分完成", "商店和仓库已开始使用独立预设")

    def _selected_preset_scope(self):
        return self.preset_target_combo.currentData()

    def _get_selected_preset_manager(self, scope):
        """Use the window-owned manager, with a lazy standalone fallback."""
        main_window = self.window()
        if scope == 'shared':
            return main_window.preset_manager
        manager = getattr(main_window, f"{scope}_preset_manager", None)
        if manager is not None:
            return manager

        from core.preset_manager import PresetManager
        return PresetManager(scope=scope)

    def _preset_error(self, title, content):
        InfoBar.error(
            title=title, content=content, orient=Qt.Horizontal,
            isClosable=True, position=InfoBarPosition.TOP,
            duration=3000, parent=self
        )

    def _preset_success(self, title, content):
        InfoBar.success(
            title=title, content=content, orient=Qt.Horizontal,
            isClosable=True, position=InfoBarPosition.TOP,
            duration=3000, parent=self
        )

    def _export_presets(self):
        """导出选定侧的预设配置文件。"""
        scope = self._selected_preset_scope()
        scope_title = self.preset_target_combo.currentText()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_filename = f"presets_{scope}_{timestamp}.json"

        file_path, _ = QFileDialog.getSaveFileName(
            self, f"导出{scope_title}预设配置", default_filename,
            "JSON Files (*.json);;All Files (*)"
        )
        if not file_path:
            return

        try:
            manager = self._get_selected_preset_manager(scope)
            if scope == 'shared' and not self.independent_loadout:
                manager.export_presets(file_path, scoring=self._collect_scoring())
            else:
                manager.export_presets(file_path)
            self._preset_success("导出成功", f"{scope_title}预设已导出到: {os.path.basename(file_path)}")
        except OSError as exc:
            write_failed(self, exc)
        except (ValueError, TypeError) as e:
            self._preset_error("导出失败", f"导出{scope_title}预设配置失败: {e}")


    def _import_presets(self):
        scope = self._selected_preset_scope()
        title = self.preset_target_combo.currentText()
        file_path, _ = QFileDialog.getOpenFileName(
            self, f"导入{title}预设配置", "", "JSON Files (*.json);;All Files (*)")
        if not file_path:
            return
        if scope == 'loadout':
            note = "只替换配装流派，不更改商店、仓库或全局评分权重。"
        elif scope == 'shared':
            note = ("商店和仓库将同时更新。旧版筛选预设不改变配装评分。"
                    if not self.independent_loadout else "商店和仓库将同时更新，独立配装库和评分权重保持不变。")
        else:
            note = "允许从旧共享预设或另一用途复制。另一侧预设和全局评分保持不变。"
        if QMessageBox.question(
                self, f"确认导入{title}预设", f"将覆盖当前{title}预设，并备份被替换的文件。\n{note}",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            manager = self._get_selected_preset_manager(scope)
            scoring = manager.import_presets(file_path, allow_cross_scope=True)
            if scope == 'shared' and not self.independent_loadout and not manager.screening_only:
                self._set_scoring_ui(normalize_scoring(scoring))
                if self._auto_save_settings() is False:
                    # 预设文件已经导入，不能将评分保存失败说成导入成功。
                    self._set_scoring_ui(self.settings.get('scoring'))
                    self.window()._on_presets_changed(scope)
                    return
            refresh = getattr(self.window(), "_on_presets_changed", None)
            if callable(refresh):
                refresh(scope)
            self._refresh_grade_display()
            self._preset_success("导入成功", f"{title}预设已导入并生效")
        except OSError as exc:
            write_failed(self, exc)
        except (ValueError, TypeError) as e:
            self._preset_error("导入失败", f"导入{title}预设配置失败: {e}")

    def _load_settings(self) -> dict:
        """加载设置"""
        first_run = not os.path.exists(self.settings_file)
        settings = self._default_settings() if first_run else load_settings_file(self.settings_file)
        steam = SaveManager.resolve_steam_path(settings.get('steam_path'))
        try:
            path = executable(settings.get('game_executable'))
        except (NavigationError, OSError, ValueError):
            path = detect_game(steam)
        paths = {'steam_path': steam, 'game_executable': str(path or '')}
        if first_run or any(settings.get(key) != value for key, value in paths.items()):
            settings.update(paths)
            write_json(self.settings_file, settings)
        settings.pop("stop_on_perfect_relic", None)
        settings["developer_mode"] = True  # 兼容旧版隐藏开发者设置的配置
        return settings

    def _default_settings(self) -> dict:
        """默认设置"""
        return {
            "protect_role_pairs": True,
            "allow_operate_favorited": False,
            "require_double_valid": True,
            "shop_require_double_valid": True,
            "shop_stop_on_perfect_relic": False,
            "game_executable": "",
            "steam_path": "",
            "experimental_repo_navigation": True,
            "experimental_relative_brightness": False,
            "error_screenshot": True,
            "ocr_debug": False,
            "timing_debug": False,
            "check_relic_id_consistency": False,
            "template_threshold": 0.7,
            "sl_mode_enabled": False,
            "developer_mode": True,
            "scoring": normalize_scoring(None)
        }

    def _auto_save_settings(self):
        """自动保存设置"""
        old_steam_path = self.settings.get("steam_path", "")

        pending = {
            **self.settings,
            "timing_debug": self.timing_debug_switch.isChecked(),
            "check_relic_id_consistency": self.check_relic_id_switch.isChecked(),
            "protect_role_pairs": self.protect_pairs_switch.isChecked(),
            "allow_operate_favorited": self.allow_favorited_switch.isChecked(),
            "require_double_valid": not self.require_double_switch.isChecked(),
            "shop_require_double_valid": not self.shop_require_double_switch.isChecked(),
            "shop_stop_on_perfect_relic": self.shop_stop_on_perfect_switch.isChecked(),
            "game_executable": self.game_path_input.text(),
            "steam_path": self.steam_path_input.text(),
            "experimental_repo_navigation": self.navigation_experiment_switch.isChecked() if hasattr(self, "navigation_experiment_switch") else self.settings.get("experimental_repo_navigation", True),
            "experimental_relative_brightness": self.relative_brightness_switch.isChecked() if hasattr(self, "relative_brightness_switch") else self.settings.get("experimental_relative_brightness", False),
            "error_screenshot": (self.error_screenshot_switch.isChecked() if hasattr(self, "error_screenshot_switch")
                                 else self.settings.get("error_screenshot", True) is True),
            "ocr_debug": self.ocr_debug_switch.isChecked() if hasattr(self, 'ocr_debug_switch') else self.settings.get("ocr_debug", False),
            "template_threshold": self._get_threshold_value(),
            "sl_mode_enabled": self.sl_mode_switch.isChecked() if hasattr(self, 'sl_mode_switch') else self.settings.get("sl_mode_enabled", False),
            "developer_mode": True,
            "scoring": self._collect_scoring()
        }

        try:
            write_json(self.settings_file, pending)
        except OSError as exc:
            write_failed(self, exc)
            return False
        self.settings = pending
        self.settings_changed.emit(self.settings)
        if self.settings['steam_path'] != old_steam_path:
            self.steam_path_changed.emit(self.settings['steam_path'])
        return True

    def _get_threshold_value(self) -> float:
        """安全获取模板匹配阈值"""
        if not hasattr(self, 'threshold_input'):
            return self.settings.get("template_threshold", 0.7)
        try:
            val = float(self.threshold_input.text())
            return max(0.0, min(1.0, val))
        except (ValueError, TypeError):
            return 0.7

    def _save_settings(self):
        """手动保存和自动保存使用同一批设置。"""
        if self._auto_save_settings():
            InfoBar.success(title='保存成功', content='设置已保存', parent=self)

    def get_settings(self) -> dict:
        """获取当前设置"""
        return self.settings

    def _finish_steam_path(self):
        self.set_steam_path(self.steam_path_input.text())

    def set_steam_path(self, steam_path: str):
        """存档页、浏览和手动输入使用相同的路径格式。"""
        path = SaveManager.resolve_steam_path(steam_path)
        self.steam_path_input.setText(path)
        if self.settings.get('steam_path') != path:
            if not self.game_path_input.text():
                self._show_game_path(detect_game(path))
            self._auto_save_settings()

    def _browse_steam_path(self):
        """浏览选择Steam安装目录"""
        dir_path = QFileDialog.getExistingDirectory(
            self, "选择Steam安装目录",
            self.steam_path_input.text() or os.path.expanduser("~")
        )
        if dir_path:
            self.set_steam_path(dir_path)


    def _create_save_settings(self) -> CardWidget:
        card = CardWidget()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 20, 20, 20)
        card_layout.setSpacing(12)
        title = QLabel("存档管理设置")
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        card_layout.addWidget(title)
        row = QHBoxLayout()
        label = QLabel("检查 ID 一致性:")
        label.setFixedWidth(150)
        self.check_relic_id_switch = SwitchButton()
        self.check_relic_id_switch.setChecked(self.settings.get("check_relic_id_consistency", False))
        self.check_relic_id_switch.checkedChanged.connect(self._auto_save_settings)
        row.addWidget(label)
        row.addWidget(self.check_relic_id_switch)
        row.addStretch()
        card_layout.addLayout(row)
        description = QLabel(
            "开启后，额外检查存档中的遗物 ID 所规定的正负词条数量和生成模板是否与实际词条对应。"
            "ID 一致性结果单独显示，不影响词条组合的合法性判定。下次存档检查生效。")
        description.setFont(QFont("Segoe UI", 8))
        description.setStyleSheet("color: gray;")
        description.setWordWrap(True)
        card_layout.addWidget(description)
        return card
