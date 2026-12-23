"""WinUI 3 设置页面（外观、终端与隐私、数据管理、关于）"""
import json
import os
from typing import List, Optional

from PyQt5.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QColor, QDesktopServices
from PyQt5.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ColorDialog,
    ComboBox,
    FluentIcon as FIF,
    InfoBar,
    InfoBarPosition,
    PushButton,
    SettingCard,
    SettingCardGroup,
    Slider,
    SmoothScrollArea,
    SpinBox,
    SwitchButton,
    TitleLabel,
    qconfig,
)

from about import AuthorCard
from config import ServerConfig, load_servers, save_servers
from theme import (
    GITHUB_ISSUES_URL,
    GITHUB_REPO_URL,
    PAGE_MARGIN,
    PRESET_ACCENT_COLORS,
    app_settings,
    bind_widget_signal,
    current_palette,
    secondary_label,
)


def _short_filename(path: str, max_len: int = 36) -> str:
    if not path:
        return "未设置"
    name = os.path.basename(path) or path
    if len(name) > max_len:
        return name[: max_len - 3] + "..."
    return name


class SettingInterface(SmoothScrollArea):
    """遵循 WinUI 3 与 March7thAssistant 排版的平滑滚动设置界面。"""

    backgroundChanged = pyqtSignal(str)
    serversImported = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent=parent)
        self.setObjectName("settingInterface")
        self._loading = True
        self._swatch_buttons: List[tuple] = []

        self._blur_timer = QTimer(self)
        self._blur_timer.setSingleShot(True)
        self._blur_timer.setInterval(80)
        self._blur_timer.timeout.connect(self._commit_blur)

        self._opacity_timer = QTimer(self)
        self._opacity_timer.setSingleShot(True)
        self._opacity_timer.setInterval(80)
        self._opacity_timer.timeout.connect(self._commit_opacity)

        self._setup_ui()
        self.load_config()
        self._loading = False
        bind_widget_signal(self, qconfig.themeChanged, "_refresh_swatches")

    def _setup_ui(self) -> None:
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea, QWidget#settingView { background: transparent; border: none; }")

        self.view = QWidget(self)
        self.view.setObjectName("settingView")
        self.setWidget(self.view)
        self.enableTransparentBackground()

        root = QVBoxLayout(self.view)
        root.setContentsMargins(PAGE_MARGIN, 20, PAGE_MARGIN, 28)
        root.setSpacing(18)

        # 页头
        header = QVBoxLayout()
        header.setSpacing(2)
        header.addWidget(TitleLabel("设置", self.view))
        header.addWidget(secondary_label(CaptionLabel("自定义 WinUI 3 外观、壁纸毛玻璃效果、终端参数与服务器数据", self.view)))
        root.addLayout(header)

        # ── 外观与个性化 ──
        appearance_group = SettingCardGroup("外观与个性化", self.view)

        # 主题模式
        self.theme_card = SettingCard(FIF.CONSTRACT, "应用主题", "切换浅色、深色或跟随系统外观", appearance_group)
        self.theme_combo = ComboBox(self.theme_card)
        self.theme_combo.addItem("跟随系统", userData="auto")
        self.theme_combo.addItem("浅色模式", userData="light")
        self.theme_combo.addItem("深色模式", userData="dark")
        self.theme_combo.setMinimumWidth(130)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        self.theme_card.hBoxLayout.addWidget(self.theme_combo)
        self.theme_card.hBoxLayout.addSpacing(16)
        appearance_group.addSettingCard(self.theme_card)

        # 主题强调色
        self.accent_card = SettingCard(FIF.PALETTE, "主题强调色", "选择按钮、选中态与图标的主色调", appearance_group)
        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(6)
        for label, hex_color in PRESET_ACCENT_COLORS:
            btn = QPushButton(self.accent_card)
            btn.setFixedSize(22, 22)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{label} ({hex_color})")
            btn.clicked.connect(lambda _checked=False, c=hex_color: self._apply_accent_color(c))
            swatch_row.addWidget(btn)
            self._swatch_buttons.append((btn, hex_color))
        self.accent_card.hBoxLayout.addLayout(swatch_row)
        self.accent_card.hBoxLayout.addSpacing(10)

        self.custom_color_btn = PushButton("自定义", self.accent_card)
        self.custom_color_btn.clicked.connect(self._pick_custom_color)
        self.accent_card.hBoxLayout.addWidget(self.custom_color_btn)
        self.accent_card.hBoxLayout.addSpacing(16)
        appearance_group.addSettingCard(self.accent_card)

        # 背景图片
        self.bg_card = SettingCard(FIF.PHOTO, "背景图片", "未设置", appearance_group)
        bg_btn = PushButton("选择图片", self.bg_card)
        bg_btn.clicked.connect(self.select_background)
        clear_bg_btn = PushButton("清除", self.bg_card)
        clear_bg_btn.clicked.connect(self.reset_background)
        self.bg_card.hBoxLayout.addWidget(bg_btn)
        self.bg_card.hBoxLayout.addSpacing(8)
        self.bg_card.hBoxLayout.addWidget(clear_bg_btn)
        self.bg_card.hBoxLayout.addSpacing(16)
        appearance_group.addSettingCard(self.bg_card)

        # 背景模糊度
        self.blur_card = SettingCard(FIF.VIEW, "背景模糊", "调整自定义壁纸的模糊半径（拖拽防抖实时预览）", appearance_group)
        self.blur_slider = Slider(Qt.Horizontal, self.blur_card)
        self.blur_slider.setRange(0, 100)
        self.blur_slider.setFixedWidth(160)
        self.blur_slider.valueChanged.connect(self._on_blur_slider_changed)
        self.blur_value_label = BodyLabel("15%", self.blur_card)
        self.blur_value_label.setFixedWidth(42)
        self.blur_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.blur_card.hBoxLayout.addWidget(self.blur_slider)
        self.blur_card.hBoxLayout.addSpacing(8)
        self.blur_card.hBoxLayout.addWidget(self.blur_value_label)
        self.blur_card.hBoxLayout.addSpacing(16)
        appearance_group.addSettingCard(self.blur_card)

        # 背景遮罩浓度
        self.opacity_card = SettingCard(FIF.BRIGHTNESS, "遮罩浓度", "调节壁纸上层毛玻璃遮罩的不透明度以保证文字可读性", appearance_group)
        self.opacity_slider = Slider(Qt.Horizontal, self.opacity_card)
        self.opacity_slider.setRange(20, 100)
        self.opacity_slider.setFixedWidth(160)
        self.opacity_slider.valueChanged.connect(self._on_opacity_slider_changed)
        self.opacity_value_label = BodyLabel("78%", self.opacity_card)
        self.opacity_value_label.setFixedWidth(42)
        self.opacity_value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.opacity_card.hBoxLayout.addWidget(self.opacity_slider)
        self.opacity_card.hBoxLayout.addSpacing(8)
        self.opacity_card.hBoxLayout.addWidget(self.opacity_value_label)
        self.opacity_card.hBoxLayout.addSpacing(16)
        appearance_group.addSettingCard(self.opacity_card)

        root.addWidget(appearance_group)

        # ── 终端与隐私 ──
        terminal_group = SettingCardGroup("终端与隐私", self.view)

        self.font_size_card = SettingCard(FIF.FONT_SIZE, "终端字体大小", "支持在终端中按 Ctrl + 滚轮临时缩放", terminal_group)
        self.font_size_spin = SpinBox(self.font_size_card)
        self.font_size_spin.setRange(9, 24)
        self.font_size_spin.valueChanged.connect(self._on_font_size_changed)
        self.font_size_card.hBoxLayout.addWidget(self.font_size_spin)
        self.font_size_card.hBoxLayout.addSpacing(16)
        terminal_group.addSettingCard(self.font_size_card)

        self.mask_card = SettingCard(FIF.HIDE, "默认隐藏主机地址", "在服务器卡片和终端标题栏中脱敏显示 IP 与端口", terminal_group)
        self.mask_switch = SwitchButton(self.mask_card)
        self.mask_switch.setOnText("开")
        self.mask_switch.setOffText("关")
        self.mask_switch.checkedChanged.connect(self._on_mask_changed)
        self.mask_card.hBoxLayout.addWidget(self.mask_switch)
        self.mask_card.hBoxLayout.addSpacing(16)
        terminal_group.addSettingCard(self.mask_card)

        root.addWidget(terminal_group)

        # ── 数据管理 ──
        data_group = SettingCardGroup("数据管理", self.view)

        export_card = SettingCard(FIF.SAVE, "导出服务器列表", "将当前服务器配置导出为 JSON 文件", data_group)
        export_btn = PushButton(FIF.SAVE, "导出", export_card)
        export_btn.clicked.connect(self.export_servers)
        export_card.hBoxLayout.addWidget(export_btn)
        export_card.hBoxLayout.addSpacing(16)
        data_group.addSettingCard(export_card)

        import_card = SettingCard(FIF.FOLDER_ADD, "导入服务器列表", "从 JSON 文件合并导入服务器配置（自动跳过重复 ID）", data_group)
        import_btn = PushButton(FIF.FOLDER_ADD, "导入", import_card)
        import_btn.clicked.connect(self.import_servers)
        import_card.hBoxLayout.addWidget(import_btn)
        import_card.hBoxLayout.addSpacing(16)
        data_group.addSettingCard(import_card)

        root.addWidget(data_group)

        # ── 关于 ──
        about_group = SettingCardGroup("关于", self.view)
        self.author_card = AuthorCard(parent=self.view)
        about_group.vBoxLayout.addWidget(self.author_card)

        repo_card = SettingCard(FIF.GITHUB, "开源仓库", "查看源代码、版本更新与使用文档", about_group)
        repo_btn = PushButton("访问", repo_card)
        repo_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_REPO_URL)))
        repo_card.hBoxLayout.addWidget(repo_btn)
        repo_card.hBoxLayout.addSpacing(16)
        about_group.addSettingCard(repo_card)

        issue_card = SettingCard(FIF.FEEDBACK, "问题反馈", "提交 Bug 报告或新功能建议", about_group)
        issue_btn = PushButton("反馈", issue_card)
        issue_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_ISSUES_URL)))
        issue_card.hBoxLayout.addWidget(issue_btn)
        issue_card.hBoxLayout.addSpacing(16)
        about_group.addSettingCard(issue_card)

        root.addWidget(about_group)
        root.addStretch(1)

    def _refresh_swatches(self, *_) -> None:
        current = QColor(app_settings.get_theme_color()).name().lower()
        p = current_palette()
        for btn, hex_color in self._swatch_buttons:
            selected = hex_color.lower() == current
            border = f"2px solid {p.text_primary}" if selected else "1px solid rgba(128, 128, 128, 0.35)"
            btn.setStyleSheet(
                f"QPushButton {{ background-color: {hex_color}; border: {border}; border-radius: 11px; }}"
                f"QPushButton:hover {{ border: 2px solid {p.text_primary}; }}"
            )

    def load_config(self) -> None:
        self._loading = True
        try:
            mode = app_settings.get_theme()
            idx = self.theme_combo.findData(mode)
            self.theme_combo.setCurrentIndex(idx if idx >= 0 else 0)

            bg_path = app_settings.get_background()
            self._update_bg_label(bg_path)

            blur = app_settings.get_blur()
            self.blur_slider.setValue(blur)
            self.blur_value_label.setText(f"{blur}%")

            opacity = app_settings.get_bg_opacity()
            self.opacity_slider.setValue(opacity)
            self.opacity_value_label.setText(f"{opacity}%")

            self.font_size_spin.setValue(app_settings.get_terminal_font_size())
            self.mask_switch.setChecked(app_settings.get_mask_server_info())
            self._refresh_swatches()
        finally:
            self._loading = False

    def _update_bg_label(self, bg_path: str) -> None:
        if bg_path:
            self.bg_card.contentLabel.setText(_short_filename(bg_path))
            self.bg_card.contentLabel.setToolTip(bg_path)
        else:
            self.bg_card.contentLabel.setText("未设置")
            self.bg_card.contentLabel.setToolTip("")

    def _on_theme_changed(self, index: int) -> None:
        if self._loading or index < 0:
            return
        mode = self.theme_combo.itemData(index) or "auto"
        app_settings.set_theme(mode)

    def _apply_accent_color(self, hex_color: str) -> None:
        app_settings.set_theme_color(hex_color)
        self._refresh_swatches()

    def _pick_custom_color(self) -> None:
        dialog = ColorDialog(QColor(app_settings.get_theme_color()), "选择主题强调色", self.window(), enableAlpha=False)
        if dialog.exec():
            self._apply_accent_color(dialog.color.name())

    def _on_blur_slider_changed(self, value: int) -> None:
        self.blur_value_label.setText(f"{value}%")
        if not self._loading:
            self._blur_timer.start()

    def _commit_blur(self) -> None:
        app_settings.set_blur(self.blur_slider.value())
        self.backgroundChanged.emit(app_settings.get_background())

    def _on_opacity_slider_changed(self, value: int) -> None:
        self.opacity_value_label.setText(f"{value}%")
        if not self._loading:
            self._opacity_timer.start()

    def _commit_opacity(self) -> None:
        app_settings.set_bg_opacity(self.opacity_slider.value())
        self.backgroundChanged.emit(app_settings.get_background())

    def _on_font_size_changed(self, value: int) -> None:
        if not self._loading:
            app_settings.set_terminal_font_size(value)

    def _on_mask_changed(self, checked: bool) -> None:
        if not self._loading:
            app_settings.set_mask_server_info(checked)

    def get_blur_value(self) -> int:
        return app_settings.get_blur()

    def get_background_path(self) -> str:
        return app_settings.get_background()

    def load_background_config(self) -> str:
        return app_settings.get_background()

    def select_background(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择背景图片",
            "",
            "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if file_path:
            app_settings.set_background(file_path)
            self._update_bg_label(file_path)
            self.backgroundChanged.emit(file_path)
            InfoBar.success("已更新", "背景图片已应用", parent=self.window(), position=InfoBarPosition.TOP)

    def reset_background(self) -> None:
        app_settings.set_background("")
        self._update_bg_label("")
        self.backgroundChanged.emit("")
        InfoBar.success("已清除", "已恢复默认 WinUI 3 外观", parent=self.window(), position=InfoBarPosition.TOP)

    def export_servers(self) -> None:
        servers = load_servers()
        if not servers:
            InfoBar.warning("提示", "当前没有可导出的服务器", parent=self.window(), position=InfoBarPosition.TOP)
            return

        file_path, _ = QFileDialog.getSaveFileName(self, "导出服务器列表", "servers.json", "JSON 文件 (*.json)")
        if not file_path:
            return
        try:
            data = [server.to_dict() for server in servers]
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            InfoBar.success("导出成功", f"已导出 {len(servers)} 台服务器", parent=self.window(), position=InfoBarPosition.TOP)
        except Exception as e:
            InfoBar.error("导出失败", str(e), parent=self.window(), position=InfoBarPosition.TOP)

    def import_servers(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "导入服务器列表", "", "JSON 文件 (*.json)")
        if not file_path:
            return
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                raise ValueError("JSON 顶层结构必须是服务器对象数组")

            existing = load_servers()
            existing_ids = {s.id for s in existing}
            added = 0
            skipped = 0

            for item in data:
                if not isinstance(item, dict):
                    skipped += 1
                    continue
                server = ServerConfig.from_dict(item)
                if server.id in existing_ids:
                    skipped += 1
                else:
                    existing.append(server)
                    existing_ids.add(server.id)
                    added += 1

            save_servers(existing)
            self.serversImported.emit()
            detail = f"新增 {added} 台服务器" + (f"，跳过重复/无效 {skipped} 项" if skipped else "")
            InfoBar.success("导入完成", detail, parent=self.window(), position=InfoBarPosition.TOP)
        except Exception as e:
            InfoBar.error("导入失败", str(e), parent=self.window(), position=InfoBarPosition.TOP)
