"""自定义 WinUI 3 作者信息卡片组件"""
import os
from typing import Optional

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QDesktopServices, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qfluentwidgets import (
    CaptionLabel,
    FluentIcon as FIF,
    PushButton,
    SimpleCardWidget,
    StrongBodyLabel,
)

from theme import (
    APP_VERSION,
    GITHUB_ISSUES_URL,
    GITHUB_REPO_URL,
    StatusPill,
    get_resource_path,
    secondary_label,
)


class RoundedAvatar(QLabel):
    """DPR 感知的圆形头像组件（避免覆盖 QWidget.size() 方法）。"""

    def __init__(self, image_path: str, avatar_size: int = 64, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.avatar_size = avatar_size
        self.setFixedSize(avatar_size, avatar_size)
        self.setStyleSheet("background: transparent;")

        if image_path and os.path.exists(image_path):
            source = QPixmap(image_path)
            if not source.isNull():
                dpr = self.devicePixelRatioF() or 1.0
                target = int(round(avatar_size * dpr))
                scaled = source.scaled(target, target, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)

                rounded = QPixmap(target, target)
                rounded.setDevicePixelRatio(dpr)
                rounded.fill(Qt.transparent)

                painter = QPainter(rounded)
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)

                path = QPainterPath()
                path.addEllipse(0, 0, avatar_size, avatar_size)
                painter.setClipPath(path)

                offset_x = (target - scaled.width()) // 2
                offset_y = (target - scaled.height()) // 2
                painter.drawPixmap(
                    int(round(offset_x / dpr)),
                    int(round(offset_y / dpr)),
                    scaled,
                )
                painter.end()
                self.setPixmap(rounded)


class AuthorCard(SimpleCardWidget):
    """遵循 WinUI 3 卡片规范与主题感知配色的作者信息卡片。"""

    def __init__(self, avatar_path: Optional[str] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setBorderRadius(8)
        resolved_avatar = avatar_path or get_resource_path("1.ico")
        self._setup_ui(resolved_avatar)

    def _setup_ui(self, avatar_path: str) -> None:
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(20, 18, 20, 18)
        main_layout.setSpacing(16)

        avatar = RoundedAvatar(avatar_path, avatar_size=64, parent=self)
        main_layout.addWidget(avatar, 0, Qt.AlignVCenter)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(4)
        text_layout.setAlignment(Qt.AlignVCenter)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        name_label = StrongBodyLabel("锦衣 · SSHBOX", self)
        version_pill = StatusPill(f"v{APP_VERSION}", kind="info", parent=self)
        license_pill = StatusPill("MITNC-1.0", kind="neutral", parent=self)
        title_row.addWidget(name_label)
        title_row.addWidget(version_pill)
        title_row.addWidget(license_pill)
        title_row.addStretch()
        text_layout.addLayout(title_row)

        desc_label = secondary_label(
            CaptionLabel("基于 PyQt5 与 PyQt-Fluent-Widgets 构建的 WinUI 3 风格 SSH & SFTP 客户端", self)
        )
        desc_label.setWordWrap(True)
        text_layout.addWidget(desc_label)

        main_layout.addLayout(text_layout, 1)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        repo_btn = PushButton(FIF.GITHUB, "GitHub", self)
        repo_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_REPO_URL)))
        btn_layout.addWidget(repo_btn)

        issue_btn = PushButton(FIF.FEEDBACK, "反馈", self)
        issue_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_ISSUES_URL)))
        btn_layout.addWidget(issue_btn)

        main_layout.addLayout(btn_layout, 0)
