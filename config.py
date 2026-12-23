"""服务器配置数据模型与 WinUI 3 配置对话框"""
import json
import os
import uuid
from dataclasses import asdict, dataclass, field, fields
from typing import List, Optional

from theme import SERVERS_CONFIG_FILE, atomic_write_json, current_palette, get_data_path

CONFIG_FILE = SERVERS_CONFIG_FILE
_KNOWN_FIELDS = None


@dataclass
class ServerConfig:
    """服务器配置"""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    host: str = ""
    port: int = 22
    username: str = ""
    password: str = ""
    description: str = ""
    key_file: str = ""
    use_key: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "ServerConfig":
        """从字典安全构建配置，忽略未知字段并规范化类型。"""
        if not isinstance(data, dict):
            return cls()

        global _KNOWN_FIELDS
        if _KNOWN_FIELDS is None:
            _KNOWN_FIELDS = {f.name for f in fields(cls)}

        filtered = {k: v for k, v in data.items() if k in _KNOWN_FIELDS}

        raw_id = filtered.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            filtered["id"] = str(uuid.uuid4())
        else:
            filtered["id"] = raw_id.strip()

        for text_key in ("name", "host", "username", "password", "description", "key_file"):
            val = filtered.get(text_key, "")
            filtered[text_key] = "" if val is None else str(val)

        try:
            port = int(filtered.get("port", 22))
        except (TypeError, ValueError):
            port = 22
        filtered["port"] = max(1, min(65535, port))

        raw_use_key = filtered.get("use_key", False)
        if isinstance(raw_use_key, str):
            filtered["use_key"] = raw_use_key.strip().lower() in ("true", "1", "yes")
        else:
            filtered["use_key"] = bool(raw_use_key)

        return cls(**filtered)


class ServerConfigManager:
    """服务器配置管理器"""

    def __init__(self, config_path: Optional[str] = None):
        self.servers: List[ServerConfig] = []
        self.config_path = config_path or get_data_path(CONFIG_FILE)
        self.load()

    def load(self) -> List[ServerConfig]:
        """从文件加载服务器配置，容忍空文件或损坏的 JSON。"""
        if not os.path.exists(self.config_path):
            self.servers = []
            return self.servers

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                raw = f.read().strip()
            if not raw:
                self.servers = []
                return self.servers
            data = json.loads(raw)
            if isinstance(data, list):
                self.servers = [ServerConfig.from_dict(item) for item in data if isinstance(item, dict)]
            else:
                self.servers = []
        except Exception as e:
            print(f"加载配置失败: {e}")
            self.servers = []
        return self.servers

    def reload(self) -> List[ServerConfig]:
        """重新从磁盘读取配置。"""
        return self.load()

    def save(self) -> bool:
        """原子写入服务器配置到文件。"""
        try:
            data = [s.to_dict() for s in self.servers]
            atomic_write_json(self.config_path, data)
            return True
        except Exception as e:
            print(f"保存配置失败: {e}")
            return False

    def add_server(self, server: ServerConfig) -> None:
        """添加服务器"""
        self.servers.append(server)
        self.save()

    def update_server(self, server: ServerConfig) -> None:
        """更新服务器配置"""
        for i, s in enumerate(self.servers):
            if s.id == server.id:
                self.servers[i] = server
                break
        self.save()

    def delete_server(self, server_id: str) -> None:
        """删除服务器"""
        self.servers = [s for s in self.servers if s.id != server_id]
        self.save()

    def get_server(self, server_id: str) -> Optional[ServerConfig]:
        """获取服务器配置"""
        for s in self.servers:
            if s.id == server_id:
                return s
        return None

    def get_all_servers(self) -> List[ServerConfig]:
        """获取所有服务器"""
        return self.servers.copy()


config_manager = ServerConfigManager()


def load_servers() -> List[ServerConfig]:
    """重新加载并返回所有服务器配置"""
    config_manager.reload()
    return config_manager.get_all_servers()


def save_servers(servers: List[ServerConfig]) -> bool:
    """保存服务器配置列表"""
    config_manager.servers = list(servers)
    return config_manager.save()


from PyQt5.QtWidgets import QFileDialog, QFormLayout, QHBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ComboBox,
    FluentIcon as FIF,
    LineEdit,
    MessageBoxBase,
    PasswordLineEdit,
    PushButton,
    SpinBox,
    SubtitleLabel,
)


class ServerConfigDialog(MessageBoxBase):
    """WinUI 3 模态服务器配置对话框，支持内联校验与完整私钥路径持久化。"""

    def __init__(self, parent: Optional[QWidget] = None, server: Optional[ServerConfig] = None):
        super().__init__(parent)
        self._is_editing = server is not None
        self.server = server or ServerConfig()
        self.key_file_path = self.server.key_file or ""

        self.title_label = SubtitleLabel("编辑服务器" if self._is_editing else "添加服务器", self)
        self.viewLayout.addWidget(self.title_label)

        form = QFormLayout()
        form.setSpacing(12)
        form.setHorizontalSpacing(14)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        self.name_edit = LineEdit(self)
        self.name_edit.setText(self.server.name)
        self.name_edit.setPlaceholderText("例如：生产环境 Web-01")
        self.name_edit.setClearButtonEnabled(True)
        form.addRow(BodyLabel("名称", self), self.name_edit)

        self.host_edit = LineEdit(self)
        self.host_edit.setText(self.server.host)
        self.host_edit.setPlaceholderText("IP 地址或域名，例如：192.168.1.10")
        self.host_edit.setClearButtonEnabled(True)
        form.addRow(BodyLabel("主机", self), self.host_edit)

        self.port_spin = SpinBox(self)
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(self.server.port if 1 <= self.server.port <= 65535 else 22)
        form.addRow(BodyLabel("端口", self), self.port_spin)

        self.username_edit = LineEdit(self)
        self.username_edit.setText(self.server.username)
        self.username_edit.setPlaceholderText("例如：root 或 ubuntu")
        self.username_edit.setClearButtonEnabled(True)
        form.addRow(BodyLabel("用户名", self), self.username_edit)

        self.auth_combo = ComboBox(self)
        self.auth_combo.addItems(["密码认证", "密钥认证"])
        self.auth_combo.setCurrentIndex(1 if self.server.use_key else 0)
        form.addRow(BodyLabel("认证方式", self), self.auth_combo)

        self.password_label = BodyLabel("密码", self)
        self.password_edit = PasswordLineEdit(self)
        self.password_edit.setText(self.server.password)
        form.addRow(self.password_label, self.password_edit)

        self.key_row_label = BodyLabel("私钥文件", self)
        self.key_row_widget = QWidget(self)
        key_layout = QHBoxLayout(self.key_row_widget)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(8)

        self.key_file_edit = LineEdit(self.key_row_widget)
        self.key_file_edit.setText(self.key_file_path)
        self.key_file_edit.setPlaceholderText("选择 OpenSSH / RSA / Ed25519 私钥路径")
        self.key_file_edit.setClearButtonEnabled(True)
        key_layout.addWidget(self.key_file_edit, 1)

        self.key_file_btn = PushButton(FIF.FOLDER, "浏览", self.key_row_widget)
        key_layout.addWidget(self.key_file_btn)
        form.addRow(self.key_row_label, self.key_row_widget)

        self.description_edit = LineEdit(self)
        self.description_edit.setText(self.server.description)
        self.description_edit.setPlaceholderText("可选，备注服务器用途")
        self.description_edit.setClearButtonEnabled(True)
        form.addRow(BodyLabel("备注", self), self.description_edit)

        self.viewLayout.addLayout(form)

        self.error_label = CaptionLabel("", self)
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.viewLayout.addWidget(self.error_label)

        self.yesButton.setText("保存" if self._is_editing else "添加")
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(520)

        # 所有信号仅连接一次，避免切换认证方式时重复绑定
        self.auth_combo.currentIndexChanged.connect(self._on_auth_changed)
        self.key_file_btn.clicked.connect(self.select_key_file)
        self.key_file_edit.textChanged.connect(self._on_key_path_edited)

        self._on_auth_changed(self.auth_combo.currentIndex())

    def _on_key_path_edited(self, text: str) -> None:
        self.key_file_path = text.strip()

    def _on_auth_changed(self, index: int) -> None:
        is_key_auth = index == 1
        self.key_row_label.setVisible(is_key_auth)
        self.key_row_widget.setVisible(is_key_auth)
        if is_key_auth:
            self.password_label.setText("密钥口令")
            self.password_edit.setPlaceholderText("可选，如果私钥未加密请留空")
        else:
            self.password_label.setText("密码")
            self.password_edit.setPlaceholderText("请输入登录密码")
        self.error_label.hide()

    def select_key_file(self) -> None:
        start_dir = os.path.dirname(self.key_file_path) if self.key_file_path else os.path.expanduser("~/.ssh")
        if not os.path.isdir(start_dir):
            start_dir = ""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 SSH 私钥文件",
            start_dir,
            "密钥文件 (*.pem *.key *.pub id_* *);;所有文件 (*)",
        )
        if file_path:
            self.key_file_path = file_path
            self.key_file_edit.setText(file_path)

    def _show_error(self, message: str) -> None:
        p = current_palette()
        self.error_label.setText(message)
        self.error_label.setStyleSheet(f"color: {p.error};")
        self.error_label.show()

    def validate(self) -> bool:
        """在关闭对话框前执行表单校验。"""
        if not self.name_edit.text().strip():
            self._show_error("请输入服务器名称")
            self.name_edit.setFocus()
            return False
        if not self.host_edit.text().strip():
            self._show_error("请输入主机 IP 地址或域名")
            self.host_edit.setFocus()
            return False
        if not self.username_edit.text().strip():
            self._show_error("请输入登录用户名")
            self.username_edit.setFocus()
            return False

        is_key_auth = self.auth_combo.currentIndex() == 1
        key_path = self.key_file_edit.text().strip()
        if is_key_auth:
            if not key_path:
                self._show_error("密钥认证模式下请选择私钥文件")
                self.key_file_edit.setFocus()
                return False
            self.key_file_path = key_path

        self.error_label.hide()
        return True

    def get_config(self) -> Optional[ServerConfig]:
        if not self.validate():
            return None

        is_key_auth = self.auth_combo.currentIndex() == 1
        return ServerConfig(
            id=self.server.id,
            name=self.name_edit.text().strip(),
            host=self.host_edit.text().strip(),
            port=int(self.port_spin.value()),
            username=self.username_edit.text().strip(),
            password=self.password_edit.text(),
            description=self.description_edit.text().strip(),
            use_key=is_key_auth,
            key_file=self.key_file_edit.text().strip() if is_key_auth else "",
        )