"""WinUI 3 异步队列化 SFTP 文件管理面板"""
import os
import posixpath
from collections import deque
from datetime import datetime
from typing import Deque, Dict, List, Optional, Tuple

from PyQt5.QtCore import QPoint, Qt, pyqtSignal
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QSizePolicy,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    Action,
    CaptionLabel,
    FluentIcon as FIF,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    MessageBox,
    ProgressBar,
    PushButton,
    RoundMenu,
    SimpleCardWidget,
    StrongBodyLabel,
    TransparentToolButton,
    TreeWidget,
)

from ssh import FileTransferWorker, SFTPListWorker, SSHClient
from theme import make_input_dialog, secondary_label


def format_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0:
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} PB"


def format_mtime(ts: int) -> str:
    if not ts:
        return "-"
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "-"


class FileTreeWidget(TreeWidget):
    """主题自适应的 SFTP 文件树（仅接收外部本地文件拖拽上传，避免内部自拖放损坏远端文件）。"""

    filesDropped = pyqtSignal(list, str)
    downloadRequested = pyqtSignal(list)
    renameRequested = pyqtSignal(str, str)
    deleteRequested = pyqtSignal(list)
    copyPathRequested = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.current_path = "/"
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setHeaderLabels(["名称", "大小", "修改时间"])
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAcceptDrops(True)
        self.setDragEnabled(False)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def dragEnterEvent(self, event) -> None:
        if event.source() is not self and event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.source() is not self and event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event) -> None:
        if event.source() is self or not event.mimeData().hasUrls():
            event.ignore()
            return
        files = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if files:
            self.filesDropped.emit(files, self.current_path)
            event.acceptProposedAction()
        else:
            event.ignore()

    def _show_context_menu(self, position: QPoint) -> None:
        clicked = self.itemAt(position)
        if clicked is None:
            return
        if not clicked.isSelected():
            self.clearSelection()
            clicked.setSelected(True)

        selected = self.selectedItems()
        menu = RoundMenu(parent=self)

        file_items = [
            (item.data(0, Qt.UserRole), item.text(0))
            for item in selected
            if not item.data(0, Qt.UserRole + 1)
        ]
        if file_items:
            dl_text = "下载" if len(file_items) == 1 else f"下载选中的 {len(file_items)} 个文件"
            dl_action = Action(FIF.DOWN, dl_text)
            dl_action.triggered.connect(lambda: self.downloadRequested.emit(file_items))
            menu.addAction(dl_action)

        if len(selected) == 1:
            remote_path = selected[0].data(0, Qt.UserRole)
            name = selected[0].text(0)
            rename_action = Action(FIF.EDIT, "重命名")
            rename_action.triggered.connect(lambda: self.renameRequested.emit(remote_path, name))
            menu.addAction(rename_action)

            copy_action = Action(FIF.COPY, "复制路径")
            copy_action.triggered.connect(lambda: self.copyPathRequested.emit(remote_path))
            menu.addAction(copy_action)

        menu.addSeparator()

        targets = [(it.data(0, Qt.UserRole), bool(it.data(0, Qt.UserRole + 1))) for it in selected]
        del_action = Action(FIF.DELETE, f"删除 ({len(targets)})" if len(targets) > 1 else "删除")
        del_action.triggered.connect(lambda: self.deleteRequested.emit(targets))
        menu.addAction(del_action)

        menu.exec(QCursor.pos())


class SFTPFileInterface(QWidget):
    """支持异步目录浏览、队列化多文件传输与安全递归删除的 WinUI 3 SFTP 面板。"""

    def __init__(self, ssh_client: SSHClient, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.ssh_client = ssh_client
        self.current_path = "/"
        self._pending_path: Optional[str] = None
        self._list_request_id = 0
        self._list_worker: Optional[SFTPListWorker] = None
        self._transfer_worker: Optional[FileTransferWorker] = None
        self._transfer_queue: Deque[Tuple[str, str, bool]] = deque()
        self._batch_total = 0
        self._batch_done = 0
        self._batch_failed = 0
        self._is_collapsed = False
        self._last_expanded_width = 420

        self._setup_ui()

    def _setup_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 12, 12, 12)
        outer.setSpacing(0)

        # 折叠态窄条
        self.collapsed_bar = SimpleCardWidget(self)
        self.collapsed_bar.setBorderRadius(8)
        self.collapsed_bar.setFixedWidth(36)
        collapsed_layout = QVBoxLayout(self.collapsed_bar)
        collapsed_layout.setContentsMargins(2, 8, 2, 8)
        collapsed_layout.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self.expand_button = TransparentToolButton(FIF.PAGE_LEFT, self.collapsed_bar)
        self.expand_button.setFixedSize(28, 28)
        self.expand_button.setToolTip("展开 SFTP 面板")
        self.expand_button.clicked.connect(lambda: self.set_collapsed(False))
        collapsed_layout.addWidget(self.expand_button)
        self.collapsed_bar.hide()
        outer.addWidget(self.collapsed_bar)

        # 展开态主卡片
        self.sftp_card = SimpleCardWidget(self)
        self.sftp_card.setBorderRadius(8)
        self.sftp_card.setMinimumWidth(350)
        self.sftp_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        layout = QVBoxLayout(self.sftp_card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # 标题行 + 操作图标
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        self.title_label = StrongBodyLabel("SFTP 文件", self.sftp_card)
        title_row.addWidget(self.title_label)
        title_row.addStretch()

        self.upload_btn = PushButton(FIF.UP, "上传", self.sftp_card)
        self.upload_btn.setFixedHeight(28)
        self.upload_btn.clicked.connect(self.upload_files)
        title_row.addWidget(self.upload_btn)

        self.download_btn = TransparentToolButton(FIF.DOWN, self.sftp_card)
        self.download_btn.setFixedSize(28, 28)
        self.download_btn.setToolTip("下载选中文件")
        self.download_btn.clicked.connect(self.download_selected)
        title_row.addWidget(self.download_btn)

        self.mkdir_btn = TransparentToolButton(FIF.FOLDER_ADD, self.sftp_card)
        self.mkdir_btn.setFixedSize(28, 28)
        self.mkdir_btn.setToolTip("新建文件夹")
        self.mkdir_btn.clicked.connect(self.create_directory)
        title_row.addWidget(self.mkdir_btn)

        self.delete_btn = TransparentToolButton(FIF.DELETE, self.sftp_card)
        self.delete_btn.setFixedSize(28, 28)
        self.delete_btn.setToolTip("删除选中项目")
        self.delete_btn.clicked.connect(self.delete_selected)
        title_row.addWidget(self.delete_btn)

        self.collapse_button = TransparentToolButton(FIF.CHEVRON_RIGHT, self.sftp_card)
        self.collapse_button.setFixedSize(28, 28)
        self.collapse_button.setToolTip("折叠 SFTP 面板")
        self.collapse_button.clicked.connect(lambda: self.set_collapsed(True))
        title_row.addWidget(self.collapse_button)
        layout.addLayout(title_row)

        # 路径导航栏
        nav_row = QHBoxLayout()
        nav_row.setSpacing(6)

        self.home_button = TransparentToolButton(FIF.HOME, self.sftp_card)
        self.home_button.setFixedSize(30, 30)
        self.home_button.setToolTip("主目录 (~)")
        self.home_button.clicked.connect(self.go_home)
        nav_row.addWidget(self.home_button)

        self.up_button = TransparentToolButton(FIF.UP, self.sftp_card)
        self.up_button.setFixedSize(30, 30)
        self.up_button.setToolTip("上级目录")
        self.up_button.clicked.connect(self.go_up)
        nav_row.addWidget(self.up_button)

        self.path_edit = LineEdit(self.sftp_card)
        self.path_edit.setPlaceholderText("输入远端路径...")
        self.path_edit.returnPressed.connect(self.navigate_to_path)
        nav_row.addWidget(self.path_edit, 1)

        self.refresh_button = TransparentToolButton(FIF.SYNC, self.sftp_card)
        self.refresh_button.setFixedSize(30, 30)
        self.refresh_button.setToolTip("刷新目录")
        self.refresh_button.clicked.connect(self.refresh)
        nav_row.addWidget(self.refresh_button)

        layout.addLayout(nav_row)

        # 文件树
        self.file_tree = FileTreeWidget(self.sftp_card)
        self.file_tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.file_tree.filesDropped.connect(self._on_files_dropped)
        self.file_tree.downloadRequested.connect(self._on_download_requested)
        self.file_tree.renameRequested.connect(self._on_rename_requested)
        self.file_tree.deleteRequested.connect(self._on_delete_requested)
        self.file_tree.copyPathRequested.connect(self._copy_path)
        layout.addWidget(self.file_tree, 1)

        # 底部状态与传输进度条
        self.status_row = QWidget(self.sftp_card)
        status_layout = QHBoxLayout(self.status_row)
        status_layout.setContentsMargins(0, 2, 0, 0)
        status_layout.setSpacing(8)

        self.status_label = secondary_label(CaptionLabel("可拖放本地文件至列表上传", self.status_row))
        status_layout.addWidget(self.status_label, 1)

        self.progress_bar = ProgressBar(self.status_row)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFixedWidth(120)
        self.progress_bar.hide()
        status_layout.addWidget(self.progress_bar)

        self.cancel_transfer_btn = TransparentToolButton(FIF.CANCEL, self.status_row)
        self.cancel_transfer_btn.setFixedSize(24, 24)
        self.cancel_transfer_btn.setToolTip("取消传输")
        self.cancel_transfer_btn.clicked.connect(self.cancel_transfers)
        self.cancel_transfer_btn.hide()
        status_layout.addWidget(self.cancel_transfer_btn)

        layout.addWidget(self.status_row)
        outer.addWidget(self.sftp_card)

    def set_collapsed(self, collapsed: bool) -> None:
        if collapsed == self._is_collapsed:
            return
        self._is_collapsed = collapsed
        if collapsed:
            if self.width() > 80:
                self._last_expanded_width = self.width()
            self.sftp_card.hide()
            self.collapsed_bar.show()
            self.setMinimumWidth(48)
            self.setMaximumWidth(48)
        else:
            self.collapsed_bar.hide()
            self.sftp_card.show()
            self.setMinimumWidth(310)
            self.setMaximumWidth(16777215)
        self.updateGeometry()

    def toggle_collapse(self) -> None:
        self.set_collapsed(not self._is_collapsed)

    def is_collapsed(self) -> bool:
        return self._is_collapsed

    def load_directory(self, path: Optional[str] = None) -> None:
        """异步加载远端目录（失败时保留原路径并弹窗提示）。"""
        if not self.ssh_client or not self.ssh_client.is_connected():
            InfoBar.error("错误", "SSH 连接已断开", parent=self.window(), position=InfoBarPosition.TOP)
            return

        target = path if path is not None else self.current_path
        target = target.strip() or "/"
        self._pending_path = target
        self._list_request_id += 1
        req_id = self._list_request_id

        if self._list_worker is not None and self._list_worker.isRunning():
            self._list_worker.cancel()

        self.refresh_button.setEnabled(False)
        self.status_label.setText("正在加载目录...")

        worker = SFTPListWorker(self.ssh_client, target, req_id)
        worker.listed.connect(self._on_dir_listed)
        worker.failed.connect(self._on_dir_failed)
        worker.finished.connect(lambda w=worker: self._release_list_worker(w))
        self._list_worker = worker
        worker.start()

    def _release_list_worker(self, worker: SFTPListWorker) -> None:
        if self._list_worker is worker:
            self._list_worker = None
            self.refresh_button.setEnabled(True)
        worker.deleteLater()

    def _on_dir_listed(self, req_id: int, resolved_path: str, entries: List[Dict]) -> None:
        if req_id != self._list_request_id:
            return
        self.current_path = resolved_path
        self._pending_path = None
        self.file_tree.current_path = resolved_path
        self.path_edit.setText(resolved_path)

        self.file_tree.clear()
        for entry in entries:
            item = QTreeWidgetItem()
            name = entry["name"]
            is_dir = bool(entry["is_dir"])
            item.setText(0, name)
            item.setText(1, "-" if is_dir else format_size(entry["size"]))
            item.setText(2, format_mtime(entry["mtime"]))
            kind_text = "符号链接" if entry.get("is_link") else ("文件夹" if is_dir else "文件")
            mode_str = entry.get("mode_str", "")
            item.setToolTip(0, f"{name}\n类型：{kind_text}" + (f"\n权限：{mode_str}" if mode_str else ""))
            item.setIcon(0, FIF.FOLDER.icon() if is_dir else FIF.DOCUMENT.icon())

            full_path = posixpath.join(resolved_path, name)
            item.setData(0, Qt.UserRole, full_path)
            item.setData(0, Qt.UserRole + 1, is_dir)
            self.file_tree.addTopLevelItem(item)

        if not self._is_transferring():
            self.status_label.setText(f"共 {len(entries)} 项")

    def _on_dir_failed(self, req_id: int, _path: str, error: str) -> None:
        if req_id != self._list_request_id:
            return
        self._pending_path = None
        self.path_edit.setText(self.current_path)
        if not self._is_transferring():
            self.status_label.setText("目录加载失败")
        InfoBar.error("加载失败", error, parent=self.window(), position=InfoBarPosition.TOP)

    def refresh(self) -> None:
        self.load_directory(self.current_path)

    def go_home(self) -> None:
        self.load_directory("~")

    def go_up(self) -> None:
        if self.current_path != "/":
            parent = posixpath.dirname(self.current_path.rstrip("/")) or "/"
            self.load_directory(parent)

    def navigate_to_path(self) -> None:
        path = self.path_edit.text().strip()
        if path:
            self.load_directory(path)

    def _on_item_double_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        is_dir = bool(item.data(0, Qt.UserRole + 1))
        remote_path = item.data(0, Qt.UserRole)
        if is_dir:
            self.load_directory(remote_path)
        else:
            self._on_download_requested([(remote_path, item.text(0))])

    def _copy_path(self, remote_path: str) -> None:
        QApplication.clipboard().setText(remote_path)
        InfoBar.success("已复制", remote_path, parent=self.window(), position=InfoBarPosition.TOP)

    def _on_files_dropped(self, files: List[str], remote_dir: str) -> None:
        tasks = []
        for local_path in files:
            if os.path.isfile(local_path):
                remote_path = posixpath.join(remote_dir, os.path.basename(local_path))
                tasks.append((local_path, remote_path, True))
        if tasks:
            self.enqueue_transfers(tasks)

    def _on_download_requested(self, file_items: List[Tuple[str, str]]) -> None:
        if not file_items:
            return
        if len(file_items) == 1:
            remote_path, file_name = file_items[0]
            local_path, _ = QFileDialog.getSaveFileName(self, "保存文件", file_name, "所有文件 (*)")
            if local_path:
                self.enqueue_transfers([(local_path, remote_path, False)])
            return

        save_dir = QFileDialog.getExistingDirectory(self, "选择保存目录")
        if save_dir:
            tasks = [(os.path.join(save_dir, name), rpath, False) for rpath, name in file_items]
            self.enqueue_transfers(tasks)

    def _on_rename_requested(self, old_path: str, old_name: str) -> None:
        if not self.ssh_client or not self.ssh_client.is_connected():
            InfoBar.error("错误", "SSH 连接已断开", parent=self.window(), position=InfoBarPosition.TOP)
            return

        new_name = make_input_dialog(self.window(), "重命名", "请输入新名称", default_text=old_name, allow_slash=False)
        if not new_name or new_name == old_name:
            return

        parent_dir = posixpath.dirname(old_path)
        new_path = posixpath.join(parent_dir, new_name)
        ok, err = self.ssh_client.rename(old_path, new_path)
        if ok:
            InfoBar.success("已重命名", f"{old_name} → {new_name}", parent=self.window(), position=InfoBarPosition.TOP)
            self.refresh()
        else:
            InfoBar.error("重命名失败", err, parent=self.window(), position=InfoBarPosition.TOP)

    def _on_delete_requested(self, targets: List[Tuple[str, bool]]) -> None:
        if not targets or not self.ssh_client or not self.ssh_client.is_connected():
            return

        msg = MessageBox(
            "确认删除",
            f"确定要删除选中的 {len(targets)} 个项目吗？目录将递归删除且不可恢复。",
            self.window(),
        )
        msg.yesButton.setText("删除")
        msg.cancelButton.setText("取消")
        if not msg.exec():
            return

        ok_count = 0
        errors: List[str] = []
        for path, is_dir in targets:
            ok, err = self.ssh_client.remove_recursive(path, is_dir=is_dir)
            if ok:
                ok_count += 1
            else:
                errors.append(f"{posixpath.basename(path)}: {err}")

        if errors:
            InfoBar.warning(
                f"部分删除失败 ({ok_count}/{len(targets)})",
                errors[0],
                parent=self.window(),
                position=InfoBarPosition.TOP,
            )
        else:
            InfoBar.success("删除成功", f"已删除 {ok_count} 个项目", parent=self.window(), position=InfoBarPosition.TOP)
        self.refresh()

    def upload_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "选择要上传的文件", "", "所有文件 (*)")
        if files:
            tasks = [(lp, posixpath.join(self.current_path, os.path.basename(lp)), True) for lp in files]
            self.enqueue_transfers(tasks)

    def download_selected(self) -> None:
        items = self.file_tree.selectedItems()
        file_items = [
            (item.data(0, Qt.UserRole), item.text(0))
            for item in items
            if not item.data(0, Qt.UserRole + 1)
        ]
        if not file_items:
            InfoBar.warning("提示", "请先选择要下载的文件", parent=self.window(), position=InfoBarPosition.TOP)
            return
        self._on_download_requested(file_items)

    def create_directory(self) -> None:
        if not self.ssh_client or not self.ssh_client.is_connected():
            InfoBar.error("错误", "SSH 连接已断开", parent=self.window(), position=InfoBarPosition.TOP)
            return

        name = make_input_dialog(self.window(), "新建文件夹", "请输入文件夹名称", allow_slash=False)
        if not name:
            return
        target = posixpath.join(self.current_path, name)
        ok, err = self.ssh_client.mkdir(target)
        if ok:
            InfoBar.success("已创建", f"文件夹「{name}」已创建", parent=self.window(), position=InfoBarPosition.TOP)
            self.refresh()
        else:
            InfoBar.error("创建失败", err, parent=self.window(), position=InfoBarPosition.TOP)

    def delete_selected(self) -> None:
        items = self.file_tree.selectedItems()
        if not items:
            InfoBar.warning("提示", "请先选择要删除的项目", parent=self.window(), position=InfoBarPosition.TOP)
            return
        targets = [(it.data(0, Qt.UserRole), bool(it.data(0, Qt.UserRole + 1))) for it in items]
        self._on_delete_requested(targets)

    # ---------- 顺序传输队列 ----------

    def _is_transferring(self) -> bool:
        return self._transfer_worker is not None and self._transfer_worker.isRunning()

    def enqueue_transfers(self, tasks: List[Tuple[str, str, bool]]) -> None:
        if not tasks:
            return
        if not self._is_transferring():
            self._batch_total = len(tasks)
            self._batch_done = 0
            self._batch_failed = 0
        else:
            self._batch_total += len(tasks)
        self._transfer_queue.extend(tasks)
        if not self._is_transferring():
            self._start_next_transfer()

    def _start_next_transfer(self) -> None:
        if not self._transfer_queue:
            self.progress_bar.hide()
            self.cancel_transfer_btn.hide()
            if self._batch_total > 0:
                if self._batch_failed > 0:
                    InfoBar.warning(
                        "传输结束",
                        f"成功 {self._batch_done} 个，失败 {self._batch_failed} 个",
                        parent=self.window(),
                        position=InfoBarPosition.TOP,
                    )
                else:
                    InfoBar.success(
                        "传输完成",
                        f"已完成 {self._batch_done} 个文件传输",
                        parent=self.window(),
                        position=InfoBarPosition.TOP,
                    )
                self.status_label.setText("传输结束")
                self.refresh()
            self._batch_total = 0
            self._batch_done = 0
            self._batch_failed = 0
            return

        local_path, remote_path, is_upload = self._transfer_queue.popleft()
        action = "上传" if is_upload else "下载"
        name = os.path.basename(local_path if is_upload else remote_path)
        current_idx = self._batch_done + self._batch_failed + 1

        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.cancel_transfer_btn.show()
        self.status_label.setText(f"{action} ({current_idx}/{self._batch_total}): {name}")

        worker = FileTransferWorker(self.ssh_client, local_path, remote_path, is_upload=is_upload)
        worker.progress.connect(lambda tr, tot, a=action, n=name, idx=current_idx: self._on_progress(tr, tot, a, n, idx))
        worker.finished_signal.connect(self._on_transfer_finished)
        self._transfer_worker = worker
        worker.start()

    def _on_progress(self, transferred: int, total: int, action: str, name: str, idx: int) -> None:
        if total > 0:
            pct = max(0, min(100, int(transferred * 100 / total)))
            self.progress_bar.setValue(pct)
            self.status_label.setText(f"{action} ({idx}/{self._batch_total}): {name} · {pct}%")

    def _on_transfer_finished(self, success: bool, message: str) -> None:
        worker = self._transfer_worker
        self._transfer_worker = None
        if worker is not None:
            worker.deleteLater()

        if success:
            self._batch_done += 1
        else:
            self._batch_failed += 1
            if message and message != "传输已取消":
                InfoBar.error("传输失败", message, parent=self.window(), position=InfoBarPosition.TOP)

        self._start_next_transfer()

    def cancel_transfers(self) -> None:
        self._transfer_queue.clear()
        if self._transfer_worker is not None and self._transfer_worker.isRunning():
            self._transfer_worker.cancel()

    def cleanup(self) -> None:
        """标签页关闭前安全取消并等待所有 SFTP 后台线程结束。"""
        self._transfer_queue.clear()
        if self._list_worker is not None:
            self._list_worker.cancel()
            if self._list_worker.isRunning():
                self._list_worker.wait(1000)
            self._list_worker = None

        if self._transfer_worker is not None:
            self._transfer_worker.cancel()
            if self._transfer_worker.isRunning():
                self._transfer_worker.wait(1500)
            self._transfer_worker = None
