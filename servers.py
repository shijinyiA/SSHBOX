"""WinUI 3 风格服务器管理仪表盘界面"""
import copy
import uuid
from typing import Dict, List, Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    CaptionLabel,
    FluentIcon as FIF,
    IconWidget,
    InfoBar,
    InfoBarPosition,
    MessageBox,
    PrimaryPushButton,
    PushButton,
    RoundMenu,
    SearchLineEdit,
    SimpleCardWidget,
    SmoothScrollArea,
    StrongBodyLabel,
    TitleLabel,
    TransparentToolButton,
    qconfig,
    themeColor,
)

from config import ServerConfig, ServerConfigDialog, load_servers, save_servers
from ssh import PingWorker
from theme import (
    CARD_SPACING,
    PAGE_MARGIN,
    EmptyStateWidget,
    StatusPill,
    app_settings,
    bind_widget_signal,
    current_palette,
    secondary_label,
)


def format_address(server: ServerConfig, masked: bool = False) -> str:
    """格式化显示 username@host:port（支持隐私掩码）。"""
    host = server.host
    port_text = str(server.port)
    if masked:
        if ":" in host:
            # IPv6
            segs = host.split(":")
            host = f"{segs[0]}:{segs[1]}:****" if len(segs) >= 2 else "****"
        elif "." in host and all(p.isdigit() for p in host.split(".")):
            parts = host.split(".")
            host = f"{parts[0]}.{parts[1]}.***.***" if len(parts) == 4 else f"{parts[0]}.***"
        else:
            host = (host[:4] + "***") if len(host) > 5 else "***"
        port_text = (port_text[0] + "*" * (len(port_text) - 1)) if len(port_text) > 2 else "**"
    return f"{server.username}@{host}:{port_text}"


class ServerCard(SimpleCardWidget):
    """单台服务器的 WinUI 3 卡片"""

    connectClicked = pyqtSignal(ServerConfig)
    pingClicked = pyqtSignal(ServerConfig)
    editClicked = pyqtSignal(ServerConfig)
    duplicateClicked = pyqtSignal(ServerConfig)
    deleteClicked = pyqtSignal(ServerConfig)

    def __init__(self, server: ServerConfig, latency_ms: Optional[int] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.server = server
        self._latency_ms = latency_ms
        self.setBorderRadius(8)
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self._setup_ui()
        bind_widget_signal(self, qconfig.themeChanged, "_refresh_icon_badge")
        bind_widget_signal(self, qconfig.themeColorChanged, "_refresh_icon_badge")

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)

        # 左侧主题色圆角图标容器
        self.icon_box = QFrame(self)
        self.icon_box.setFixedSize(42, 42)
        icon_layout = QHBoxLayout(self.icon_box)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_layout.setAlignment(Qt.AlignCenter)
        self.icon_widget = IconWidget(FIF.GLOBE if self.server.use_key else FIF.IOT, self.icon_box)
        self.icon_widget.setFixedSize(20, 20)
        icon_layout.addWidget(self.icon_widget)
        self._refresh_icon_badge()
        layout.addWidget(self.icon_box, 0, Qt.AlignVCenter)

        # 中间信息区
        info_layout = QVBoxLayout()
        info_layout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self.name_label = StrongBodyLabel(self.server.name or self.server.host, self)
        top_row.addWidget(self.name_label)

        auth_text = "密钥认证" if self.server.use_key else "密码认证"
        auth_kind = "info" if self.server.use_key else "neutral"
        self.auth_pill = StatusPill(auth_text, kind=auth_kind, parent=self)
        top_row.addWidget(self.auth_pill)

        self.latency_pill = StatusPill("未检测", kind="neutral", parent=self)
        top_row.addWidget(self.latency_pill)
        self.update_latency(self._latency_ms)

        top_row.addStretch()
        info_layout.addLayout(top_row)

        self.addr_label = secondary_label(CaptionLabel("", self))
        self.update_privacy()
        info_layout.addWidget(self.addr_label)

        if self.server.description:
            self.desc_label = secondary_label(CaptionLabel(self.server.description, self))
            self.desc_label.setWordWrap(True)
            info_layout.addWidget(self.desc_label)

        layout.addLayout(info_layout, 1)

        # 右侧操作按钮
        actions = QHBoxLayout()
        actions.setSpacing(6)

        self.connect_btn = PrimaryPushButton(FIF.PLAY, "连接", self)
        self.connect_btn.setFixedHeight(32)
        self.connect_btn.clicked.connect(lambda: self.connectClicked.emit(self.server))
        actions.addWidget(self.connect_btn)

        self.ping_btn = TransparentToolButton(FIF.SYNC, self)
        self.ping_btn.setFixedSize(32, 32)
        self.ping_btn.setToolTip("检测延迟")
        self.ping_btn.clicked.connect(lambda: self.pingClicked.emit(self.server))
        actions.addWidget(self.ping_btn)

        self.edit_btn = TransparentToolButton(FIF.EDIT, self)
        self.edit_btn.setFixedSize(32, 32)
        self.edit_btn.setToolTip("编辑")
        self.edit_btn.clicked.connect(lambda: self.editClicked.emit(self.server))
        actions.addWidget(self.edit_btn)

        self.copy_btn = TransparentToolButton(FIF.COPY, self)
        self.copy_btn.setFixedSize(32, 32)
        self.copy_btn.setToolTip("复制")
        self.copy_btn.clicked.connect(lambda: self.duplicateClicked.emit(self.server))
        actions.addWidget(self.copy_btn)

        self.delete_btn = TransparentToolButton(FIF.DELETE, self)
        self.delete_btn.setFixedSize(32, 32)
        self.delete_btn.setToolTip("删除")
        self.delete_btn.clicked.connect(lambda: self.deleteClicked.emit(self.server))
        actions.addWidget(self.delete_btn)

        layout.addLayout(actions, 0)

    def _refresh_icon_badge(self, *_) -> None:
        c = themeColor()
        self.icon_box.setStyleSheet(
            f"QFrame {{ background-color: rgba({c.red()}, {c.green()}, {c.blue()}, 0.14); border-radius: 8px; border: none; }}"
        )

    def update_privacy(self) -> None:
        masked = app_settings.get_mask_server_info()
        self.addr_label.setText(format_address(self.server, masked=masked))

    def update_latency(self, latency_ms: Optional[int], testing: bool = False) -> None:
        self._latency_ms = latency_ms
        if testing:
            self.latency_pill.set_status("探测中...", "info")
        elif latency_ms is None:
            self.latency_pill.set_status("未检测", "neutral")
        elif latency_ms < 0:
            self.latency_pill.set_status("超时", "error")
        elif latency_ms < 100:
            self.latency_pill.set_status(f"{latency_ms} ms", "success")
        elif latency_ms < 250:
            self.latency_pill.set_status(f"{latency_ms} ms", "warning")
        else:
            self.latency_pill.set_status(f"{latency_ms} ms", "error")

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.connectClicked.emit(self.server)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _show_context_menu(self, _pos) -> None:
        menu = RoundMenu(parent=self)
        connect_action = Action(FIF.PLAY, "连接")
        connect_action.triggered.connect(lambda: self.connectClicked.emit(self.server))
        menu.addAction(connect_action)

        ping_action = Action(FIF.SYNC, "检测延迟")
        ping_action.triggered.connect(lambda: self.pingClicked.emit(self.server))
        menu.addAction(ping_action)

        menu.addSeparator()

        edit_action = Action(FIF.EDIT, "编辑")
        edit_action.triggered.connect(lambda: self.editClicked.emit(self.server))
        menu.addAction(edit_action)

        dup_action = Action(FIF.COPY, "复制服务器")
        dup_action.triggered.connect(lambda: self.duplicateClicked.emit(self.server))
        menu.addAction(dup_action)

        menu.addSeparator()

        del_action = Action(FIF.DELETE, "删除")
        del_action.triggered.connect(lambda: self.deleteClicked.emit(self.server))
        menu.addAction(del_action)

        menu.exec(QCursor.pos())


class ServerListWidget(QWidget):
    """WinUI 3 服务器列表仪表盘，支持搜索过滤、批量异步测速与卡片管理。"""

    connectRequested = pyqtSignal(ServerConfig)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("serverInterface")
        self.servers: List[ServerConfig] = load_servers()
        self._latencies: Dict[str, int] = {}
        self._cards: Dict[str, ServerCard] = {}
        self._ping_workers: Dict[str, PingWorker] = {}
        self._setup_ui()
        self.refresh_cards()
        bind_widget_signal(self, app_settings.privacyChanged, "_on_privacy_changed")

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(PAGE_MARGIN, 20, PAGE_MARGIN, 20)
        root.setSpacing(14)

        # 页头
        header = QHBoxLayout()
        header.setSpacing(12)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.title_label = TitleLabel("服务器管理", self)
        self.summary_label = secondary_label(CaptionLabel("", self))
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.summary_label)
        header.addLayout(title_col, 1)
        root.addLayout(header)

        # 工具栏：搜索 + 全部测速 + 添加服务器
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        self.search_edit = SearchLineEdit(self)
        self.search_edit.setPlaceholderText("搜索名称、主机、用户名或备注...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self.refresh_cards)
        self.search_edit.searchSignal.connect(self.refresh_cards)
        toolbar.addWidget(self.search_edit, 1)

        self.ping_all_btn = PushButton(FIF.SYNC, "全部测速", self)
        self.ping_all_btn.clicked.connect(self.ping_all_servers)
        toolbar.addWidget(self.ping_all_btn)

        self.add_server_btn = PrimaryPushButton(FIF.ADD, "添加服务器", self)
        self.add_server_btn.clicked.connect(self.add_server)
        toolbar.addWidget(self.add_server_btn)

        root.addLayout(toolbar)

        # 内容堆栈：卡片滚动区 / 空状态 / 搜索无结果
        self.stack = QStackedWidget(self)
        self.stack.setStyleSheet("background: transparent;")

        self.scroll_area = SmoothScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setStyleSheet("QScrollArea, QWidget#serverListContainer { background: transparent; border: none; }")

        self.list_container = QWidget()
        self.list_container.setObjectName("serverListContainer")
        self.cards_layout = QVBoxLayout(self.list_container)
        self.cards_layout.setContentsMargins(0, 4, 4, 16)
        self.cards_layout.setSpacing(CARD_SPACING)
        self.cards_layout.addStretch(1)

        self.scroll_area.setWidget(self.list_container)
        self.scroll_area.enableTransparentBackground()
        self.stack.addWidget(self.scroll_area)

        self.empty_state = EmptyStateWidget(
            FIF.IOT,
            "还没有添加任何服务器",
            "添加您的第一台 SSH 服务器，即可开启交互式终端与 SFTP 文件传输。",
            action_text="添加服务器",
            parent=self,
        )
        self.empty_state.clicked.connect(self.add_server)
        self.stack.addWidget(self.empty_state)

        self.no_result_state = EmptyStateWidget(
            FIF.SEARCH,
            "未找到匹配的服务器",
            "请尝试调整搜索关键词，或清空搜索框查看全部服务器。",
            action_text="清空搜索",
            parent=self,
        )
        self.no_result_state.clicked.connect(self.search_edit.clear)
        self.stack.addWidget(self.no_result_state)

        root.addWidget(self.stack, 1)

    def _on_privacy_changed(self, _masked: bool = False) -> None:
        for card in self._cards.values():
            card.update_privacy()

    def _filtered_servers(self) -> List[ServerConfig]:
        query = self.search_edit.text().strip().lower()
        if not query:
            return list(self.servers)
        matched = []
        for s in self.servers:
            haystack = " ".join([s.name, s.host, str(s.port), s.username, s.description]).lower()
            if query in haystack:
                matched.append(s)
        return matched

    def refresh_cards(self, *_args) -> None:
        # 清理现有卡片（先隐藏并脱离父控件，避免 deleteLater 生效前在 (0,0) 残留重影）
        for card in self._cards.values():
            self.cards_layout.removeWidget(card)
            card.hide()
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()

        total = len(self.servers)
        key_count = sum(1 for s in self.servers if s.use_key)
        self.summary_label.setText(
            f"共 {total} 台服务器 · 密钥认证 {key_count} 台 · 双击卡片快速连接"
            if total > 0
            else "管理您的 SSH 服务器连接、认证方式与延迟状态"
        )
        self.ping_all_btn.setEnabled(total > 0)

        if total == 0:
            self.stack.setCurrentWidget(self.empty_state)
            return

        filtered = self._filtered_servers()
        if not filtered:
            self.stack.setCurrentWidget(self.no_result_state)
            return

        self.stack.setCurrentWidget(self.scroll_area)

        for idx, server in enumerate(filtered):
            card = ServerCard(server, latency_ms=self._latencies.get(server.id), parent=self.list_container)
            card.connectClicked.connect(self.connectRequested.emit)
            card.pingClicked.connect(self.ping_server)
            card.editClicked.connect(self.edit_server)
            card.duplicateClicked.connect(self.duplicate_server)
            card.deleteClicked.connect(self.delete_server)
            self.cards_layout.insertWidget(idx, card)
            self._cards[server.id] = card

    def reload_servers(self) -> None:
        """从磁盘重新加载服务器列表（用于导入后即时同步）。"""
        self.servers = load_servers()
        valid_ids = {s.id for s in self.servers}
        self._latencies = {k: v for k, v in self._latencies.items() if k in valid_ids}
        self.refresh_cards()

    def load_server_list(self) -> None:
        """兼容旧方法名。"""
        self.refresh_cards()

    def add_server(self) -> None:
        dialog = ServerConfigDialog(self.window())
        if dialog.exec():
            config = dialog.get_config()
            if config:
                self.servers.append(config)
                save_servers(self.servers)
                self.refresh_cards()
                InfoBar.success(
                    "已添加",
                    f"服务器「{config.name}」已保存",
                    parent=self.window(),
                    position=InfoBarPosition.TOP,
                )

    def edit_server(self, server: ServerConfig) -> None:
        dialog = ServerConfigDialog(self.window(), server=server)
        if dialog.exec():
            updated = dialog.get_config()
            if updated:
                for i, s in enumerate(self.servers):
                    if s.id == updated.id:
                        self.servers[i] = updated
                        break
                save_servers(self.servers)
                self.refresh_cards()
                InfoBar.success(
                    "已更新",
                    f"服务器「{updated.name}」配置已更新",
                    parent=self.window(),
                    position=InfoBarPosition.TOP,
                )

    def duplicate_server(self, server: ServerConfig) -> None:
        cloned = copy.deepcopy(server)
        cloned.id = str(uuid.uuid4())
        cloned.name = f"{server.name} (副本)"
        self.servers.append(cloned)
        save_servers(self.servers)
        self.refresh_cards()
        InfoBar.success(
            "已复制",
            f"已创建「{cloned.name}」",
            parent=self.window(),
            position=InfoBarPosition.TOP,
        )

    def delete_server(self, server: ServerConfig) -> None:
        msg = MessageBox("确认删除", f"确定要删除服务器「{server.name}」吗？此操作无法撤销。", self.window())
        msg.yesButton.setText("删除")
        msg.cancelButton.setText("取消")
        if msg.exec():
            self.servers = [s for s in self.servers if s.id != server.id]
            self._latencies.pop(server.id, None)
            save_servers(self.servers)
            self.refresh_cards()
            InfoBar.success(
                "已删除",
                f"已移除「{server.name}」",
                parent=self.window(),
                position=InfoBarPosition.TOP,
            )

    def ping_server(self, server: ServerConfig) -> None:
        existing = self._ping_workers.get(server.id)
        if existing is not None and existing.isRunning():
            return

        card = self._cards.get(server.id)
        if card is not None:
            card.update_latency(None, testing=True)

        worker = PingWorker(server.id, server.host, server.port)
        worker.ping_result.connect(self._on_ping_result)
        worker.finished.connect(lambda sid=server.id, w=worker: self._cleanup_worker(sid, w))
        self._ping_workers[server.id] = worker
        worker.start()

    def ping_all_servers(self) -> None:
        for server in self.servers:
            self.ping_server(server)

    def _on_ping_result(self, server_id: str, latency_ms: int) -> None:
        self._latencies[server_id] = latency_ms
        card = self._cards.get(server_id)
        if card is not None:
            card.update_latency(latency_ms, testing=False)

    def _cleanup_worker(self, server_id: str, worker: PingWorker) -> None:
        if self._ping_workers.get(server_id) is worker:
            self._ping_workers.pop(server_id, None)
        worker.deleteLater()

    def cleanup(self) -> None:
        """退出应用前安全等待所有延迟探测线程结束。"""
        workers = list(self._ping_workers.values())
        self._ping_workers.clear()
        for worker in workers:
            if worker.isRunning():
                worker.quit()
                worker.wait(1500)