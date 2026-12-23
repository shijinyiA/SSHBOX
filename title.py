"""WinUI 3 自定义标题栏"""
import os
from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QWidget
from qfluentwidgets import (
    FluentIcon as FIF,
    FluentTitleBar,
    TransparentToolButton,
    isDarkTheme,
    qconfig,
)

from theme import APP_TITLE, StatusPill, app_settings, bind_widget_signal, get_resource_path


class SSHTitleBar(FluentTitleBar):
    """基于 FluentTitleBar 的原生 WinUI 3 标题栏，支持活跃会话数徽章与快速明暗主题切换。"""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(46)

        icon_path = get_resource_path("1.ico")
        if os.path.exists(icon_path):
            self.setIcon(QIcon(icon_path))
        self.setTitle(APP_TITLE)

        # 活跃会话徽章（无会话时自动隐藏）
        self.session_pill = StatusPill("", kind="info", parent=self)
        self.session_pill.hide()

        # 快速明暗主题切换按钮
        self.theme_button = TransparentToolButton(FIF.CONSTRACT, self)
        self.theme_button.setFixedSize(36, 32)
        self.theme_button.setToolTip("切换浅色 / 深色主题")
        self.theme_button.clicked.connect(self._toggle_theme)

        # 插入到窗口控制按钮布局 (self.vBoxLayout) 左侧
        insert_idx = self.hBoxLayout.indexOf(self.vBoxLayout)
        if insert_idx < 0:
            insert_idx = self.hBoxLayout.count()
        self.hBoxLayout.insertWidget(insert_idx, self.session_pill, 0, Qt.AlignRight | Qt.AlignVCenter)
        self.hBoxLayout.insertSpacing(insert_idx + 1, 8)
        self.hBoxLayout.insertWidget(insert_idx + 2, self.theme_button, 0, Qt.AlignRight | Qt.AlignVCenter)
        self.hBoxLayout.insertSpacing(insert_idx + 3, 6)

        self._update_theme_tooltip()
        bind_widget_signal(self, qconfig.themeChanged, "_update_theme_tooltip")

    def _toggle_theme(self) -> None:
        app_settings.toggle_theme()

    def _update_theme_tooltip(self, *_) -> None:
        if isDarkTheme():
            self.theme_button.setToolTip("切换到浅色主题")
        else:
            self.theme_button.setToolTip("切换到深色主题")

    def set_session_count(self, count: int) -> None:
        """更新标题栏活跃会话数量徽章。"""
        if count > 0:
            self.session_pill.set_status(f"{count} 个会话", "info")
            self.session_pill.show()
        else:
            self.session_pill.hide()

    def set_title(self, title: str) -> None:
        self.setTitle(title)