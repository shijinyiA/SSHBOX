"""基于 WinUI 3 Fluent TabBar 的多会话终端工作区"""
import uuid
from dataclasses import dataclass
from typing import Dict, Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import QHBoxLayout, QSplitter, QStackedWidget, QVBoxLayout, QWidget
from qfluentwidgets import (
    Action,
    FluentIcon as FIF,
    MessageBox,
    RoundMenu,
    TabBar,
    TabCloseButtonDisplayMode,
)

from config import ServerConfig, load_servers
from sftp import SFTPFileInterface
from terminal import SSHTerminalInterface
from theme import EmptyStateWidget, make_input_dialog


@dataclass
class SessionRecord:
    route_key: str
    name: str
    server: ServerConfig
    splitter: QSplitter
    terminal: SSHTerminalInterface
    sftp: Optional[SFTPFileInterface] = None


class TerminalTabWidget(QWidget):
    """使用唯一 route_key 管理多标签终端，彻底消除拖拽重排或关闭首标签页导致的索引越界崩溃。"""

    disconnected = pyqtSignal()
    openServersRequested = pyqtSignal()
    sessionCountChanged = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("terminalInterface")
        self._sessions: Dict[str, SessionRecord] = {}
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 0)
        layout.setSpacing(0)

        # 顶部 Fluent TabBar
        bar_row = QHBoxLayout()
        bar_row.setContentsMargins(4, 0, 4, 0)
        bar_row.setSpacing(0)

        self.tab_bar = TabBar(self)
        self.tab_bar.setMovable(True)
        self.tab_bar.setScrollable(True)
        self.tab_bar.setTabShadowEnabled(True)
        self.tab_bar.setAddButtonVisible(True)
        self.tab_bar.setCloseButtonDisplayMode(TabCloseButtonDisplayMode.ON_HOVER)
        self.tab_bar.setTabMaximumWidth(220)
        self.tab_bar.setContextMenuPolicy(Qt.CustomContextMenu)

        self.tab_bar.tabAddRequested.connect(self._show_quick_connect_menu)
        self.tab_bar.tabCloseRequested.connect(self.close_terminal_by_index)
        self.tab_bar.currentChanged.connect(self._on_current_tab_changed)
        self.tab_bar.tabBarDoubleClicked.connect(self.rename_terminal_by_index)
        self.tab_bar.customContextMenuRequested.connect(self._show_tab_context_menu)

        bar_row.addWidget(self.tab_bar)
        layout.addLayout(bar_row)

        # 内容区堆栈（空状态 + 各会话 Splitter）
        self.stack = QStackedWidget(self)
        self.stack.setStyleSheet("background: transparent;")

        self.empty_state = EmptyStateWidget(
            FIF.COMMAND_PROMPT,
            "暂无活跃终端会话",
            "前往服务器管理页面双击任意服务器，或点击上方「+」快速建立新的 SSH 连接。",
            action_text="前往服务器管理",
            parent=self,
        )
        self.empty_state.clicked.connect(self.openServersRequested.emit)
        self.stack.addWidget(self.empty_state)
        layout.addWidget(self.stack, 1)

        self.tab_bar.hide()

    def _show_quick_connect_menu(self) -> None:
        servers = load_servers()
        menu = RoundMenu(parent=self)
        if servers:
            for srv in servers:
                label = f"{srv.name}  ({srv.username}@{srv.host})" if srv.name else f"{srv.username}@{srv.host}"
                action = Action(FIF.IOT, label)
                action.triggered.connect(lambda _checked=False, s=srv: self.add_terminal(s))
                menu.addAction(action)
            menu.addSeparator()
        open_mgr = Action(FIF.ADD, "打开服务器管理...")
        open_mgr.triggered.connect(self.openServersRequested.emit)
        menu.addAction(open_mgr)
        menu.exec(QCursor.pos())

    def _show_tab_context_menu(self, _pos) -> None:
        current = self.tab_bar.currentTab()
        if current is None:
            return
        route_key = current.routeKey()
        if route_key not in self._sessions:
            return

        menu = RoundMenu(parent=self)
        rename_action = Action(FIF.EDIT, "重命名标签页")
        rename_action.triggered.connect(lambda: self.rename_terminal(route_key))
        menu.addAction(rename_action)

        sftp_action = Action(FIF.FOLDER, "展开/折叠 SFTP 面板")
        sftp_action.triggered.connect(lambda: self._toggle_sftp(route_key))
        menu.addAction(sftp_action)

        menu.addSeparator()

        close_action = Action(FIF.CLOSE, "关闭标签页")
        close_action.triggered.connect(lambda: self.close_terminal(route_key))
        menu.addAction(close_action)
        menu.exec(QCursor.pos())

    def add_terminal(self, server: ServerConfig, custom_name: Optional[str] = None, auto_connect: bool = True) -> str:
        """创建并添加新的终端标签页，返回唯一 route_key。"""
        route_key = f"ssh-{uuid.uuid4().hex}"
        tab_name = (custom_name or server.name or server.host).strip()

        terminal = SSHTerminalInterface(server)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(4)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(terminal)

        record = SessionRecord(
            route_key=route_key,
            name=tab_name,
            server=server,
            splitter=splitter,
            terminal=terminal,
            sftp=None,
        )
        self._sessions[route_key] = record

        self.stack.addWidget(splitter)
        self.tab_bar.show()
        self.tab_bar.addTab(routeKey=route_key, text=f"{tab_name} (连接中...)" if auto_connect else tab_name, icon=FIF.COMMAND_PROMPT)
        self.tab_bar.setCurrentTab(route_key)
        self.stack.setCurrentWidget(splitter)

        # 在启动连接前先绑定全部信号，避免极快连接或失败时的信号竞态
        terminal.connectSucceeded.connect(lambda rk=route_key: self._on_connect_succeeded(rk))
        terminal.connectFailed.connect(lambda err, rk=route_key: self._on_connect_failed(rk, err))
        terminal.disconnected.connect(lambda rk=route_key: self._on_terminal_disconnected(rk))
        terminal.toggleSftpRequested.connect(lambda rk=route_key: self._toggle_sftp(rk))

        if auto_connect:
            terminal.connect_to_server()

        self.sessionCountChanged.emit(len(self._sessions))
        return route_key

    def _on_connect_succeeded(self, route_key: str) -> None:
        record = self._sessions.get(route_key)
        if record is None:
            return

        idx = self._find_tab_index(route_key)
        if idx >= 0:
            self.tab_bar.setTabText(idx, record.name)

        ssh_client = record.terminal.get_ssh_client()
        if ssh_client is not None:
            if record.sftp is not None:
                record.sftp.cleanup()
                record.sftp.deleteLater()
                record.sftp = None
            sftp = SFTPFileInterface(ssh_client)
            record.splitter.addWidget(sftp)
            record.splitter.setStretchFactor(0, 3)
            record.splitter.setStretchFactor(1, 2)
            record.splitter.setSizes([710, 490])
            record.sftp = sftp
            sftp.load_directory("~")

    def _on_connect_failed(self, route_key: str, _error: str) -> None:
        record = self._sessions.get(route_key)
        if record is None:
            return
        idx = self._find_tab_index(route_key)
        if idx >= 0:
            self.tab_bar.setTabText(idx, f"{record.name} (失败)")

    def _on_terminal_disconnected(self, route_key: str) -> None:
        record = self._sessions.get(route_key)
        if record is None:
            return
        idx = self._find_tab_index(route_key)
        if idx >= 0:
            self.tab_bar.setTabText(idx, f"{record.name} (已断开)")

    def _toggle_sftp(self, route_key: str) -> None:
        record = self._sessions.get(route_key)
        if record is None or record.sftp is None:
            return
        record.sftp.toggle_collapse()
        if not record.sftp.is_collapsed():
            total = max(1, record.splitter.width())
            sftp_w = max(320, min(int(total * 0.40), 520))
            record.splitter.setSizes([max(360, total - sftp_w), sftp_w])

    def _find_tab_index(self, route_key: str) -> int:
        for i in range(self.tab_bar.count()):
            item = self.tab_bar.tabItem(i)
            if item is not None and item.routeKey() == route_key:
                return i
        return -1

    def _on_current_tab_changed(self, index: int) -> None:
        if index < 0:
            self.stack.setCurrentWidget(self.empty_state)
            return
        item = self.tab_bar.tabItem(index)
        if item is None:
            return
        record = self._sessions.get(item.routeKey())
        if record is not None:
            self.stack.setCurrentWidget(record.splitter)

    def close_terminal_by_index(self, index: int) -> None:
        item = self.tab_bar.tabItem(index)
        if item is None:
            return
        self.close_terminal(item.routeKey())

    def close_terminal(self, route_key: str, force: bool = False) -> None:
        record = self._sessions.get(route_key)
        if record is None:
            return

        if not force and record.terminal.is_active_session():
            msg = MessageBox("确认关闭", f"确定要关闭并断开终端「{record.name}」吗？", self.window())
            msg.yesButton.setText("关闭")
            msg.cancelButton.setText("取消")
            if not msg.exec():
                return

        self._sessions.pop(route_key, None)

        if record.sftp is not None:
            record.sftp.cleanup()
        record.terminal.disconnect()

        idx = self._find_tab_index(route_key)
        if idx >= 0:
            self.tab_bar.removeTab(idx)

        self.stack.removeWidget(record.splitter)
        record.splitter.deleteLater()

        count = len(self._sessions)
        self.sessionCountChanged.emit(count)
        if count == 0:
            self.tab_bar.hide()
            self.stack.setCurrentWidget(self.empty_state)
            self.disconnected.emit()

    def rename_terminal_by_index(self, index: int) -> None:
        item = self.tab_bar.tabItem(index)
        if item is None:
            return
        self.rename_terminal(item.routeKey())

    def rename_terminal(self, route_key: str) -> None:
        record = self._sessions.get(route_key)
        if record is None:
            return
        new_name = make_input_dialog(self.window(), "重命名终端", "请输入新的标签页名称", default_text=record.name)
        if not new_name:
            return
        record.name = new_name
        record.terminal.set_display_name(new_name)
        idx = self._find_tab_index(route_key)
        if idx >= 0:
            self.tab_bar.setTabText(idx, new_name)

    def close_all_terminals(self) -> None:
        """退出应用时强制关闭所有终端会话与 SFTP 线程。"""
        for route_key in list(self._sessions.keys()):
            self.close_terminal(route_key, force=True)

    def has_terminals(self) -> bool:
        return len(self._sessions) > 0

    def session_count(self) -> int:
        return len(self._sessions)
