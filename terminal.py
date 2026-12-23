"""交互式 PTY SSH 终端界面与 ANSI 渲染器"""
from typing import Dict, Optional

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont, QFontMetricsF, QTextCharFormat, QTextCursor
from PyQt5.QtWidgets import QApplication, QFrame, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget
from qfluentwidgets import (
    Action,
    CaptionLabel,
    FluentIcon as FIF,
    InfoBar,
    InfoBarPosition,
    PushButton,
    RoundMenu,
    SimpleCardWidget,
    StrongBodyLabel,
    TransparentToolButton,
    qconfig,
)

from ansi import AnsiParser, TextStyle
from config import ServerConfig
from ssh import SSHClient, SSHConnectWorker, SSHShellWorker, SystemInfoWorker
from theme import StatusPill, app_settings, bind_widget_signal, current_palette, secondary_label

_MONO_FONT_FAMILIES = ["Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono", "Courier New"]


def _choose_mono_font(size: int) -> QFont:
    font = QFont(_MONO_FONT_FAMILIES[0], size)
    font.setFamilies(_MONO_FONT_FAMILIES)
    font.setStyleHint(QFont.Monospace)
    return font


def mask_server_info(host: str, port: int) -> str:
    """将 IPv4 / IPv6 / 域名与端口进行脱敏掩码处理。"""
    host = (host or "").strip()
    if not host:
        masked_host = "***"
    elif ":" in host:
        # IPv6
        segs = host.split(":")
        masked_host = f"{segs[0]}:{segs[1]}:****" if len(segs) >= 2 else "****"
    elif "." in host and all(p.isdigit() for p in host.split(".")):
        parts = host.split(".")
        if len(parts) == 4:
            masked_host = f"{parts[0]}.{parts[1]}.***.***"
        else:
            masked_host = f"{parts[0]}.***"
    else:
        masked_host = (host[:4] + "***") if len(host) > 5 else "***"

    port_str = str(port)
    masked_port = (port_str[0] + "*" * (len(port_str) - 1)) if len(port_str) > 2 else "**"
    return f"{masked_host}:{masked_port}"


class TerminalWidget(QPlainTextEdit):
    """支持 ANSI 色彩、交互式按键、CJK 输入法与 PTY 尺寸同步的终端组件。"""

    inputData = pyqtSignal(str)
    terminalResized = pyqtSignal(int, int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.ansi_parser = AnsiParser()
        self._font_size = app_settings.get_terminal_font_size()
        self._default_fg = QColor("#dcdfe4")
        self._default_bg = QColor("#181a1f")

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(100)
        self._resize_timer.timeout.connect(self._emit_terminal_size)

        self._setup_ui()
        bind_widget_signal(self, app_settings.terminalSettingsChanged, "_apply_font_from_settings")
        bind_widget_signal(self, qconfig.themeChanged, "_apply_style")

    def _setup_ui(self) -> None:
        self.setMaximumBlockCount(5000)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setCursorWidth(2)
        self.setUndoRedoEnabled(False)
        self.setAcceptDrops(False)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.setFont(_choose_mono_font(self._font_size))
        self._apply_style()

    def _apply_style(self, *_) -> None:
        p = current_palette()
        self._default_fg = QColor(p.terminal_fg)
        self._default_bg = QColor(p.terminal_bg)
        self.setStyleSheet(
            f"QPlainTextEdit {{"
            f"  background-color: {p.terminal_bg};"
            f"  color: {p.terminal_fg};"
            f"  border: none;"
            f"  padding: 10px 12px;"
            f"  selection-background-color: #3e4451;"
            f"  selection-color: #ffffff;"
            f"}}"
        )

    def _apply_font_from_settings(self) -> None:
        self.set_font_size(app_settings.get_terminal_font_size())

    def set_font_size(self, size: int) -> None:
        clamped = max(9, min(24, int(size)))
        if clamped != self._font_size:
            self._font_size = clamped
            self.setFont(_choose_mono_font(self._font_size))
            self._emit_terminal_size()

    def terminal_grid_size(self) -> tuple:
        """根据当前视口宽度和字体度量估算终端行列数 (cols, rows)。"""
        metrics = QFontMetricsF(self.font())
        char_w = max(1.0, metrics.horizontalAdvance("M"))
        line_h = max(1.0, metrics.height())
        vw = max(1, self.viewport().width() - 24)
        vh = max(1, self.viewport().height() - 20)
        cols = max(20, int(vw // char_w))
        rows = max(5, int(vh // line_h))
        return cols, rows

    def _emit_terminal_size(self) -> None:
        cols, rows = self.terminal_grid_size()
        self.terminalResized.emit(cols, rows)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._resize_timer.start()

    def _build_char_format(self, style: TextStyle) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fg = QColor(style.fg) if style.fg else self._default_fg
        if style.dim:
            fg = QColor(fg)
            fg.setAlpha(175)
        fmt.setForeground(fg)
        if style.bg:
            fmt.setBackground(QColor(style.bg))
        fmt.setFontWeight(QFont.Bold if style.bold else QFont.Normal)
        fmt.setFontItalic(style.italic)
        fmt.setFontUnderline(style.underline)
        return fmt

    def feed_output(self, text: str) -> None:
        """解析 ANSI 序列并增量写入终端缓冲。"""
        events = self.ansi_parser.feed(text)
        if not events:
            return

        cursor = self.textCursor()
        cursor.beginEditBlock()
        for kind, payload, style in events:
            if kind == "text":
                fmt = self._build_char_format(style)
                cursor.insertText(payload, fmt)
            elif kind == "newline":
                cursor.movePosition(QTextCursor.EndOfBlock)
                cursor.insertText("\n")
            elif kind == "cr":
                cursor.movePosition(QTextCursor.StartOfBlock)
            elif kind == "bs":
                if cursor.positionInBlock() > 0:
                    cursor.movePosition(QTextCursor.Left)
            elif kind == "clear_line":
                mode = payload
                if mode == 0:
                    cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                    cursor.removeSelectedText()
                elif mode == 1:
                    cursor.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
                    cursor.removeSelectedText()
                elif mode == 2:
                    cursor.movePosition(QTextCursor.StartOfBlock)
                    cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                    cursor.removeSelectedText()
            elif kind == "clear_screen":
                cursor.select(QTextCursor.Document)
                cursor.removeSelectedText()
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def append_notice(self, message: str, is_error: bool = False) -> None:
        """写入本地状态/错误提示行。"""
        p = current_palette()
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(p.error if is_error else "#7cc3f2"))
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(message, fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def clear_terminal(self) -> None:
        self.ansi_parser.reset()
        self.clear()

    def _copy_selection(self) -> bool:
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return False
        text = cursor.selectedText().replace("\u2029", "\n")
        QApplication.clipboard().setText(text)
        cursor.clearSelection()
        self.setTextCursor(cursor)
        InfoBar.success("已复制", "选中的终端文本已复制到剪贴板", parent=self.window(), position=InfoBarPosition.TOP)
        return True

    def _paste_clipboard(self) -> None:
        text = QApplication.clipboard().text()
        if text:
            normalized = text.replace("\r\n", "\r").replace("\n", "\r")
            self.inputData.emit(normalized)

    def insertFromMimeData(self, source) -> None:
        if source.hasText():
            text = source.text().replace("\r\n", "\r").replace("\n", "\r")
            self.inputData.emit(text)

    def inputMethodEvent(self, event) -> None:
        commit = event.commitString()
        if commit:
            self.inputData.emit(commit)
            event.accept()
            return
        event.ignore()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.set_font_size(self._font_size + 1)
            elif delta < 0:
                self.set_font_size(self._font_size - 1)
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)

        # Ctrl+Shift+C: 强制复制
        if ctrl and shift and key == Qt.Key_C:
            self._copy_selection()
            return

        # Ctrl+V / Ctrl+Shift+V: 粘贴
        if ctrl and key == Qt.Key_V:
            self._paste_clipboard()
            return

        # Ctrl+C: 有选区则复制，否则发送中断信号 \x03
        if ctrl and key == Qt.Key_C:
            if self.textCursor().hasSelection():
                self._copy_selection()
            else:
                self.inputData.emit("\x03")
            return

        # Ctrl+A..Z 控制字符
        if ctrl and not shift and Qt.Key_A <= key <= Qt.Key_Z:
            ctrl_code = chr(key - Qt.Key_A + 1)
            self.inputData.emit(ctrl_code)
            return

        special_map = {
            Qt.Key_Return: "\r",
            Qt.Key_Enter: "\r",
            Qt.Key_Backspace: "\x7f",
            Qt.Key_Tab: "\t",
            Qt.Key_Backtab: "\x1b[Z",
            Qt.Key_Escape: "\x1b",
            Qt.Key_Up: "\x1b[A",
            Qt.Key_Down: "\x1b[B",
            Qt.Key_Right: "\x1b[C",
            Qt.Key_Left: "\x1b[D",
            Qt.Key_Home: "\x1b[H",
            Qt.Key_End: "\x1b[F",
            Qt.Key_Delete: "\x1b[3~",
            Qt.Key_Insert: "\x1b[2~",
            Qt.Key_PageUp: "\x1b[5~",
            Qt.Key_PageDown: "\x1b[6~",
        }
        if key in special_map:
            self.inputData.emit(special_map[key])
            return

        text = event.text()
        if text:
            self.inputData.emit(text)

    def _show_context_menu(self, _pos) -> None:
        menu = RoundMenu(parent=self)
        copy_action = Action(FIF.COPY, "复制")
        copy_action.setEnabled(self.textCursor().hasSelection())
        copy_action.triggered.connect(self._copy_selection)
        menu.addAction(copy_action)

        paste_action = Action(FIF.DOCUMENT, "粘贴")
        paste_action.triggered.connect(self._paste_clipboard)
        menu.addAction(paste_action)

        menu.addSeparator()

        select_all_action = Action(FIF.VIEW, "全选")
        select_all_action.triggered.connect(self.selectAll)
        menu.addAction(select_all_action)

        clear_action = Action(FIF.DELETE, "清屏")
        clear_action.triggered.connect(self.clear_terminal)
        menu.addAction(clear_action)

        menu.exec(QCursor.pos())


class SSHTerminalInterface(QWidget):
    """单个 SSH 终端会话界面（状态栏 + 系统遥测 + 交互式终端 + 快捷命令栏）。"""

    connectSucceeded = pyqtSignal()
    connectFailed = pyqtSignal(str)
    disconnected = pyqtSignal()
    toggleSftpRequested = pyqtSignal()

    def __init__(self, server: ServerConfig, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.server = server
        self.ssh_client: Optional[SSHClient] = None
        self.connect_worker: Optional[SSHConnectWorker] = None
        self.shell_worker: Optional[SSHShellWorker] = None
        self.system_info_worker: Optional[SystemInfoWorker] = None
        self.system_info: Dict[str, str] = {}
        self._mask_host = app_settings.get_mask_server_info()
        self._disconnect_emitted = False
        self._state = "idle"  # idle | connecting | connected | failed | disconnected

        self._setup_ui()
        bind_widget_signal(self, qconfig.themeChanged, "_refresh_terminal_frame")

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 8, 12)
        layout.setSpacing(10)

        # 顶部会话状态与遥测卡片
        header_card = SimpleCardWidget(self)
        header_card.setBorderRadius(8)
        header_layout = QVBoxLayout(header_card)
        header_layout.setContentsMargins(14, 10, 14, 10)
        header_layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        self.conn_pill = StatusPill("未连接", kind="neutral", parent=header_card)
        top_row.addWidget(self.conn_pill)

        self.status_label = StrongBodyLabel(self.server.name or self.server.host, header_card)
        top_row.addWidget(self.status_label)

        self.host_label = secondary_label(CaptionLabel("", header_card))
        top_row.addWidget(self.host_label)

        self.mask_btn = TransparentToolButton(FIF.VIEW if self._mask_host else FIF.HIDE, header_card)
        self.mask_btn.setFixedSize(28, 28)
        self.mask_btn.setToolTip("显示/隐藏主机地址")
        self.mask_btn.clicked.connect(self._toggle_mask)
        top_row.addWidget(self.mask_btn)
        self._update_host_label()

        top_row.addStretch()

        self.reconnect_btn = PushButton(FIF.SYNC, "重连", header_card)
        self.reconnect_btn.setFixedHeight(30)
        self.reconnect_btn.hide()
        self.reconnect_btn.clicked.connect(self.reconnect)
        top_row.addWidget(self.reconnect_btn)

        self.sftp_toggle_btn = TransparentToolButton(FIF.FOLDER, header_card)
        self.sftp_toggle_btn.setFixedSize(30, 30)
        self.sftp_toggle_btn.setToolTip("展开/折叠 SFTP 面板")
        self.sftp_toggle_btn.clicked.connect(self.toggleSftpRequested.emit)
        top_row.addWidget(self.sftp_toggle_btn)

        self.clear_button = TransparentToolButton(FIF.DELETE, header_card)
        self.clear_button.setFixedSize(30, 30)
        self.clear_button.setToolTip("清屏")
        self.clear_button.clicked.connect(self.clear_terminal)
        top_row.addWidget(self.clear_button)

        self.disconnect_button = PushButton(FIF.CLOSE, "断开", header_card)
        self.disconnect_button.setFixedHeight(30)
        self.disconnect_button.clicked.connect(self.disconnect)
        top_row.addWidget(self.disconnect_button)

        header_layout.addLayout(top_row)

        telemetry_row = QHBoxLayout()
        telemetry_row.setSpacing(6)
        self.system_info_label = secondary_label(CaptionLabel("等待建立连接以采集系统信息...", header_card))
        self.system_info_label.setWordWrap(True)
        telemetry_row.addWidget(self.system_info_label, 1)

        self.refresh_info_btn = TransparentToolButton(FIF.SYNC, header_card)
        self.refresh_info_btn.setFixedSize(24, 24)
        self.refresh_info_btn.setToolTip("刷新系统信息")
        self.refresh_info_btn.setEnabled(False)
        self.refresh_info_btn.clicked.connect(self.fetch_system_info)
        telemetry_row.addWidget(self.refresh_info_btn)

        header_layout.addLayout(telemetry_row)
        layout.addWidget(header_card)

        # 终端主视图容器
        self.terminal_frame = QFrame(self)
        term_layout = QVBoxLayout(self.terminal_frame)
        term_layout.setContentsMargins(2, 2, 2, 2)
        self.terminal = TerminalWidget(self.terminal_frame)
        self.terminal.inputData.connect(self._send_input)
        self.terminal.terminalResized.connect(self._on_terminal_resized)
        term_layout.addWidget(self.terminal)
        self._refresh_terminal_frame()
        layout.addWidget(self.terminal_frame, 1)

        # 快捷命令栏
        quick_row = QHBoxLayout()
        quick_row.setSpacing(6)
        quick_commands = [
            ("ls -la", "列出当前目录文件"),
            ("pwd", "显示当前路径"),
            ("df -h", "查看磁盘占用"),
            ("free -h", "查看内存占用"),
            ("uname -a", "查看内核信息"),
            ("uptime", "查看运行时长"),
        ]
        for cmd, tip in quick_commands:
            btn = PushButton(cmd, self)
            btn.setFixedHeight(28)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _checked=False, c=cmd: self.send_command(c))
            quick_row.addWidget(btn)
        quick_row.addStretch()
        layout.addLayout(quick_row)

    def _refresh_terminal_frame(self, *_) -> None:
        p = current_palette()
        self.terminal_frame.setStyleSheet(
            f"QFrame {{"
            f"  background-color: {p.terminal_bg};"
            f"  border: 1px solid {p.terminal_border};"
            f"  border-radius: 8px;"
            f"}}"
        )

    def _toggle_mask(self) -> None:
        self._mask_host = not self._mask_host
        self.mask_btn.setIcon(FIF.VIEW if self._mask_host else FIF.HIDE)
        self._update_host_label()

    def _update_host_label(self) -> None:
        if self._mask_host:
            text = mask_server_info(self.server.host, self.server.port)
        else:
            text = f"{self.server.username}@{self.server.host}:{self.server.port}"
        self.host_label.setText(text)

    def set_display_name(self, name: str) -> None:
        self.status_label.setText(name)

    def is_active_session(self) -> bool:
        return self._state in ("connecting", "connected")

    def connect_to_server(self) -> bool:
        """异步连接到服务器并启动交互式 PTY Shell。"""
        self._stop_workers()
        self._disconnect_emitted = False
        self._state = "connecting"
        self.conn_pill.set_status("连接中...", "info")
        self.reconnect_btn.hide()
        self.refresh_info_btn.setEnabled(False)
        self.disconnect_button.setEnabled(True)

        self.terminal.append_notice(f"正在连接至 {self.server.name or self.server.host}...\n")

        self.ssh_client = SSHClient(self.server)
        self.connect_worker = SSHConnectWorker(self.ssh_client)
        self.connect_worker.connected.connect(self._on_connect_success)
        self.connect_worker.failed.connect(self._on_connect_failed)
        self.connect_worker.start()
        return True

    def reconnect(self) -> None:
        self.terminal.clear_terminal()
        self.connect_to_server()

    def _on_connect_success(self) -> None:
        if not self.ssh_client or not self.ssh_client.is_connected():
            self._on_connect_failed("连接已中断")
            return

        self._state = "connected"
        self.conn_pill.set_status("已连接", "success")
        self.reconnect_btn.hide()
        self.refresh_info_btn.setEnabled(True)
        self.system_info_label.setText("正在采集系统信息...")

        cols, rows = self.terminal.terminal_grid_size()
        channel = self.ssh_client.open_shell(cols=cols, rows=rows)
        if channel is not None:
            self.shell_worker = SSHShellWorker(channel)
            self.shell_worker.output_ready.connect(self.terminal.feed_output)
            self.shell_worker.session_closed.connect(self._on_shell_closed)
            self.shell_worker.start()
        else:
            self.terminal.append_notice("警告：无法打开交互式 Shell 通道。\n", is_error=True)

        self.fetch_system_info()
        self.connectSucceeded.emit()
        self.terminal.setFocus()

    def _on_connect_failed(self, error: str) -> None:
        self._state = "failed"
        self.conn_pill.set_status("连接失败", "error")
        self.reconnect_btn.show()
        self.refresh_info_btn.setEnabled(False)
        self.system_info_label.setText("连接失败，无法获取系统信息")
        self.terminal.append_notice(f"\n错误：{error}\n", is_error=True)
        self.connectFailed.emit(error)

    def _on_shell_closed(self) -> None:
        if self._state == "connected":
            self._state = "disconnected"
            self.conn_pill.set_status("已断开", "warning")
            self.reconnect_btn.show()
            self.refresh_info_btn.setEnabled(False)
            self.terminal.append_notice("\n[会话已由远端关闭]\n")
            if not self._disconnect_emitted:
                self._disconnect_emitted = True
                self.disconnected.emit()

    def _send_input(self, data: str) -> None:
        if self.ssh_client and self.ssh_client.is_connected():
            self.ssh_client.send_shell_input(data)

    def send_command(self, command: str) -> None:
        """向当前交互式 Shell 发送快捷命令。"""
        if not self.ssh_client or not self.ssh_client.is_connected():
            InfoBar.warning("未连接", "当前终端未连接到服务器", parent=self.window(), position=InfoBarPosition.TOP)
            return
        cmd = command.strip()
        if cmd == "clear":
            self.clear_terminal()
            return
        self.ssh_client.send_shell_input(cmd + "\n")
        self.terminal.setFocus()

    def _on_terminal_resized(self, cols: int, rows: int) -> None:
        if self.ssh_client and self.ssh_client.is_connected():
            self.ssh_client.resize_shell(cols, rows)

    def fetch_system_info(self) -> None:
        if not self.ssh_client or not self.ssh_client.is_connected():
            return
        if self.system_info_worker is not None and self.system_info_worker.isRunning():
            return
        worker = SystemInfoWorker(self.ssh_client)
        worker.info_ready.connect(self._on_system_info_ready)
        self.system_info_worker = worker
        worker.start()

    def _on_system_info_ready(self, info: Dict[str, str]) -> None:
        self.system_info = info
        cores = f" ({info['cores']}C)" if info.get("cores") else ""
        parts = [
            f"CPU: {info.get('cpu', '未知')}{cores}",
            f"内存: {info.get('memory_used', '?')}/{info.get('memory_total', '?')} ({info.get('memory_percent', '?')})",
            f"磁盘: {info.get('disk_used', '?')}/{info.get('disk_total', '?')} ({info.get('disk_percent', '?')})",
            f"系统: {info.get('os', '未知')}",
        ]
        if info.get("uptime") and info["uptime"] != "未知":
            parts.append(f"运行: {info['uptime']}")
        self.system_info_label.setText("  ·  ".join(parts))

    def get_system_info(self) -> Dict[str, str]:
        return self.system_info

    def clear_terminal(self) -> None:
        self.terminal.clear_terminal()
        self.terminal.setFocus()

    def _stop_workers(self) -> None:
        if self.system_info_worker is not None:
            self.system_info_worker.cancel()
            if self.system_info_worker.isRunning():
                self.system_info_worker.wait(1000)
            self.system_info_worker = None

        if self.shell_worker is not None:
            self.shell_worker.stop()
            if self.shell_worker.isRunning():
                self.shell_worker.wait(1500)
            self.shell_worker = None

        if self.connect_worker is not None:
            if self.connect_worker.isRunning():
                self.connect_worker.wait(1500)
            self.connect_worker = None

    def disconnect(self) -> None:
        """幂等地断开连接并释放所有后台线程。"""
        if self._state == "disconnected" and self.ssh_client is None:
            return
        self._state = "disconnected"
        self.conn_pill.set_status("已断开", "neutral")
        self.reconnect_btn.show()
        self.refresh_info_btn.setEnabled(False)

        self._stop_workers()
        if self.ssh_client is not None:
            client = self.ssh_client
            self.ssh_client = None
            client.disconnect()

        if not self._disconnect_emitted:
            self._disconnect_emitted = True
            self.disconnected.emit()

    def get_ssh_client(self) -> Optional[SSHClient]:
        return self.ssh_client
