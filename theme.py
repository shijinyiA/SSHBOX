"""WinUI 3 design tokens, PyInstaller-safe paths, persistent settings, and shared UI widgets."""
import json
import os
import sys
import tempfile
import weakref
from dataclasses import dataclass
from typing import Optional

from PyQt5 import sip
from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    IconWidget,
    LineEdit,
    MessageBoxBase,
    PrimaryPushButton,
    SubtitleLabel,
    Theme,
    isDarkTheme,
    qconfig,
    setTheme,
    setThemeColor,
)

APP_NAME = "SSHBOX"
APP_TITLE = "SSHBOX"
APP_VERSION = "2.0.0"
APP_CONFIG_FILE = "app_config.json"
SERVERS_CONFIG_FILE = "servers.json"
GITHUB_REPO_URL = "https://github.com/shijinyiA/SSHBOX"
GITHUB_ISSUES_URL = "https://github.com/shijinyiA/SSHBOX/issues"

# 4 px WinUI 3 layout grid constants (inspired by March7thAssistant design_tokens.py)
GRID = 4
PAGE_MARGIN = 28
CARD_SPACING = 12
CARD_PADDING = 16
CARD_RADIUS = 8
DIALOG_RADIUS = 12
CONTROL_RADIUS = 6


@dataclass(frozen=True)
class Palette:
    """Semantic WinUI 3 color tokens for Light and Dark modes."""
    success: str
    success_bg: str
    warning: str
    warning_bg: str
    error: str
    error_bg: str
    info: str
    info_bg: str
    neutral: str
    neutral_bg: str
    text_primary: str
    text_secondary: str
    surface_card: str
    surface_card_hover: str
    surface_border: str
    scrim_rgb: tuple
    terminal_bg: str
    terminal_fg: str
    terminal_border: str


LIGHT_PALETTE = Palette(
    success="#0f7b0f",
    success_bg="rgba(15, 123, 15, 0.10)",
    warning="#9d5d00",
    warning_bg="rgba(157, 93, 0, 0.12)",
    error="#c42b1c",
    error_bg="rgba(196, 43, 28, 0.10)",
    info="#005fb8",
    info_bg="rgba(0, 95, 184, 0.10)",
    neutral="#5c5c5c",
    neutral_bg="rgba(0, 0, 0, 0.06)",
    text_primary="#1a1a1a",
    text_secondary="#5f6368",
    surface_card="rgba(255, 255, 255, 0.78)",
    surface_card_hover="rgba(255, 255, 255, 0.92)",
    surface_border="rgba(0, 0, 0, 0.08)",
    scrim_rgb=(243, 243, 243),
    terminal_bg="#181a1f",
    terminal_fg="#dcdfe4",
    terminal_border="rgba(0, 0, 0, 0.18)",
)

DARK_PALETTE = Palette(
    success="#6ccb5f",
    success_bg="rgba(108, 203, 95, 0.16)",
    warning="#fce100",
    warning_bg="rgba(252, 225, 0, 0.14)",
    error="#ff99a4",
    error_bg="rgba(255, 153, 164, 0.16)",
    info="#60cdff",
    info_bg="rgba(96, 205, 255, 0.16)",
    neutral="#c8c8c8",
    neutral_bg="rgba(255, 255, 255, 0.10)",
    text_primary="#f3f3f3",
    text_secondary="#b5b5b5",
    surface_card="rgba(42, 42, 46, 0.76)",
    surface_card_hover="rgba(54, 54, 60, 0.90)",
    surface_border="rgba(255, 255, 255, 0.09)",
    scrim_rgb=(28, 28, 32),
    terminal_bg="#14161a",
    terminal_fg="#dcdfe4",
    terminal_border="rgba(255, 255, 255, 0.10)",
)

PRESET_ACCENT_COLORS = (
    ("WinUI 蓝", "#0078d4"),
    ("天青蓝", "#0099bc"),
    ("翡翠绿", "#107c10"),
    ("暮光紫", "#744da9"),
    ("珊瑚粉", "#d94f7a"),
    ("琥珀橙", "#d87400"),
)


def current_palette() -> Palette:
    """Return active color palette matching current Fluent theme."""
    return DARK_PALETTE if isDarkTheme() else LIGHT_PALETTE


def get_app_dir() -> str:
    """Directory containing the executable (frozen) or source files."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def get_resource_path(relative_path: str) -> str:
    """Resolve read-only bundled resource path safely in dev and PyInstaller builds."""
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, relative_path)


def _is_dir_writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        test_file = os.path.join(path, ".sshbox_write_test")
        with open(test_file, "w", encoding="utf-8") as f:
            f.write("")
        os.remove(test_file)
        return True
    except OSError:
        return False


def get_data_path(relative_path: str) -> str:
    """Resolve writable user data file path, falling back to ~/.sshbox if app dir is read-only."""
    app_dir = get_app_dir()
    if _is_dir_writable(app_dir):
        return os.path.join(app_dir, relative_path)

    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
        fallback_dir = os.path.join(appdata, APP_NAME)
    else:
        fallback_dir = os.path.join(os.path.expanduser("~"), ".sshbox")
    os.makedirs(fallback_dir, exist_ok=True)
    return os.path.join(fallback_dir, relative_path)


def atomic_write_json(path: str, payload: object) -> None:
    """Write JSON atomically using a sibling temporary file."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.flush()
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


DEFAULT_SETTINGS = {
    "theme": "auto",            # "light" | "dark" | "auto"
    "theme_color": "#0078d4",
    "background": "",
    "blur": 15,                 # 0..100
    "bg_opacity": 78,           # 20..100 (scrim opacity %)
    "terminal_font_size": 11,   # 9..24
    "mask_server_info": True,
}


class AppSettings(QObject):
    """Centralized, fault-tolerant application settings manager backed by app_config.json."""

    themeChanged = pyqtSignal()
    themeColorChanged = pyqtSignal(str)
    backgroundChanged = pyqtSignal()
    terminalSettingsChanged = pyqtSignal()
    privacyChanged = pyqtSignal(bool)

    def __init__(self, config_path: Optional[str] = None, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.config_path = config_path or get_data_path(APP_CONFIG_FILE)
        self._data = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> dict:
        """Load configuration gracefully, tolerating missing, blank, or corrupt JSON."""
        self._data = dict(DEFAULT_SETTINGS)
        if not os.path.exists(self.config_path):
            return self._data.copy()

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                raw = f.read().strip()
            if raw:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    self._data.update(loaded)
        except Exception as e:
            print(f"加载应用配置失败，已使用默认值: {e}")

        self._normalize()
        return self._data.copy()

    def _normalize(self) -> None:
        theme = str(self._data.get("theme", "auto")).lower()
        if theme not in ("light", "dark", "auto"):
            theme = "auto"
        self._data["theme"] = theme

        color = str(self._data.get("theme_color", "#0078d4"))
        if not QColor(color).isValid():
            color = "#0078d4"
        self._data["theme_color"] = color

        bg = self._data.get("background", "")
        self._data["background"] = bg if isinstance(bg, str) else ""

        self._data["blur"] = self._clamp_int(self._data.get("blur", 15), 0, 100, 15)
        self._data["bg_opacity"] = self._clamp_int(self._data.get("bg_opacity", 78), 20, 100, 78)
        self._data["terminal_font_size"] = self._clamp_int(
            self._data.get("terminal_font_size", 11), 9, 24, 11
        )
        self._data["mask_server_info"] = bool(self._data.get("mask_server_info", True))

    @staticmethod
    def _clamp_int(value, low: int, high: int, default: int) -> int:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return default
        return max(low, min(high, num))

    def save(self) -> bool:
        """Persist current configuration atomically; never crashes on corrupt prior files."""
        try:
            self._normalize()
            atomic_write_json(self.config_path, self._data)
            return True
        except Exception as e:
            print(f"保存应用配置失败: {e}")
            return False

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def apply_theme(self) -> None:
        """Apply saved theme mode and accent color to qfluentwidgets."""
        if QApplication.instance() is None:
            return
        mode = self.get_theme()
        theme_enum = {
            "light": Theme.LIGHT,
            "dark": Theme.DARK,
            "auto": Theme.AUTO,
        }.get(mode, Theme.AUTO)
        setTheme(theme_enum, save=False)
        setThemeColor(self.get_theme_color(), save=False)

    def get_theme(self) -> str:
        return self._data["theme"]

    def set_theme(self, mode: str, save: bool = True) -> None:
        mode = mode.lower() if isinstance(mode, str) else "auto"
        if mode not in ("light", "dark", "auto"):
            mode = "auto"
        self._data["theme"] = mode
        if save:
            self.save()
        if QApplication.instance() is not None:
            theme_enum = {"light": Theme.LIGHT, "dark": Theme.DARK, "auto": Theme.AUTO}[mode]
            setTheme(theme_enum, save=False)
        self.themeChanged.emit()

    def toggle_theme(self) -> str:
        """Toggle explicitly between dark and light themes."""
        new_mode = "light" if isDarkTheme() else "dark"
        self.set_theme(new_mode)
        return new_mode

    def get_theme_color(self) -> str:
        return self._data["theme_color"]

    def set_theme_color(self, color: str, save: bool = True) -> None:
        if not QColor(color).isValid():
            return
        self._data["theme_color"] = QColor(color).name()
        if save:
            self.save()
        if QApplication.instance() is not None:
            setThemeColor(self._data["theme_color"], save=False)
        self.themeColorChanged.emit(self._data["theme_color"])

    def get_background(self) -> str:
        return self._data["background"]

    def set_background(self, path: str, save: bool = True) -> None:
        self._data["background"] = path or ""
        if save:
            self.save()
        self.backgroundChanged.emit()

    def get_blur(self) -> int:
        return self._data["blur"]

    def set_blur(self, value: int, save: bool = True) -> None:
        self._data["blur"] = self._clamp_int(value, 0, 100, 15)
        if save:
            self.save()
        self.backgroundChanged.emit()

    def get_bg_opacity(self) -> int:
        return self._data["bg_opacity"]

    def set_bg_opacity(self, value: int, save: bool = True) -> None:
        self._data["bg_opacity"] = self._clamp_int(value, 20, 100, 78)
        if save:
            self.save()
        self.backgroundChanged.emit()

    def get_terminal_font_size(self) -> int:
        return self._data["terminal_font_size"]

    def set_terminal_font_size(self, size: int, save: bool = True) -> None:
        self._data["terminal_font_size"] = self._clamp_int(size, 9, 24, 11)
        if save:
            self.save()
        self.terminalSettingsChanged.emit()

    def get_mask_server_info(self) -> bool:
        return bool(self._data["mask_server_info"])

    def set_mask_server_info(self, masked: bool, save: bool = True) -> None:
        self._data["mask_server_info"] = bool(masked)
        if save:
            self.save()
        self.privacyChanged.emit(self._data["mask_server_info"])


app_settings = AppSettings()


def bind_widget_signal(widget: QWidget, signal, method_name: str) -> None:
    """Safely connect a widget method to a long-lived signal without leaking or crashing after deletion."""
    wref = weakref.ref(widget)

    def _slot(*_args):
        target = wref()
        if target is None or sip.isdeleted(target):
            try:
                signal.disconnect(_slot)
            except (TypeError, RuntimeError):
                pass
            return
        getattr(target, method_name)()

    signal.connect(_slot)


def secondary_label(label: QLabel) -> QLabel:
    """Apply theme-aware secondary ink color to a label safely across its lifetime."""
    wref = weakref.ref(label)

    def _apply(*_args):
        target = wref()
        if target is None or sip.isdeleted(target):
            try:
                qconfig.themeChanged.disconnect(_apply)
            except (TypeError, RuntimeError):
                pass
            return
        p = current_palette()
        target.setStyleSheet(f"color: {p.text_secondary}; background: transparent;")

    _apply()
    qconfig.themeChanged.connect(_apply)
    return label


class Divider(QFrame):
    """Subtle 1 px horizontal divider adapting to Light/Dark theme."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self._apply_style()
        bind_widget_signal(self, qconfig.themeChanged, "_apply_style")

    def _apply_style(self, *_):
        p = current_palette()
        self.setStyleSheet(f"background-color: {p.surface_border}; border: none;")


class StatusPill(QLabel):
    """Compact rounded status badge following WinUI 3 semantic colors."""

    def __init__(self, text: str = "", kind: str = "neutral", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self._kind = kind
        self.setAlignment(Qt.AlignCenter)
        self.setContentsMargins(0, 0, 0, 0)
        self._apply_style()
        bind_widget_signal(self, qconfig.themeChanged, "_apply_style")

    def set_status(self, text: str, kind: str = "neutral") -> None:
        self._kind = kind
        self.setText(text)
        self._apply_style()

    def _apply_style(self, *_):
        p = current_palette()
        mapping = {
            "success": (p.success, p.success_bg),
            "warning": (p.warning, p.warning_bg),
            "error": (p.error, p.error_bg),
            "info": (p.info, p.info_bg),
            "neutral": (p.neutral, p.neutral_bg),
        }
        fg, bg = mapping.get(self._kind, mapping["neutral"])
        self.setStyleSheet(
            f"QLabel {{"
            f"  color: {fg};"
            f"  background-color: {bg};"
            f"  border-radius: 10px;"
            f"  padding: 2px 8px;"
            f"  font-size: 11px;"
            f"  font-weight: 500;"
            f"}}"
        )


class EmptyStateWidget(QWidget):
    """Centered WinUI 3 empty state with icon, title, subtitle, and optional CTA."""

    clicked = pyqtSignal()

    def __init__(
        self,
        icon,
        title: str,
        description: str,
        action_text: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setContentsMargins(32, 48, 32, 48)
        layout.setSpacing(10)

        self.icon_widget = IconWidget(icon, self)
        self.icon_widget.setFixedSize(48, 48)
        icon_row = QHBoxLayout()
        icon_row.setAlignment(Qt.AlignCenter)
        icon_row.addWidget(self.icon_widget)
        layout.addLayout(icon_row)

        layout.addSpacing(4)

        self.title_label = SubtitleLabel(title, self)
        self.title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.title_label)

        self.desc_label = secondary_label(CaptionLabel(description, self))
        self.desc_label.setAlignment(Qt.AlignCenter)
        self.desc_label.setWordWrap(True)
        self.desc_label.setMaximumWidth(420)
        layout.addWidget(self.desc_label)

        self.action_button = None
        if action_text:
            layout.addSpacing(8)
            self.action_button = PrimaryPushButton(action_text, self)
            self.action_button.clicked.connect(self.clicked.emit)
            btn_row = QHBoxLayout()
            btn_row.setAlignment(Qt.AlignCenter)
            btn_row.addWidget(self.action_button)
            layout.addLayout(btn_row)


class _TextInputDialog(MessageBoxBase):
    """Fluent modal text input dialog replacing QInputDialog."""

    def __init__(
        self,
        title: str,
        placeholder: str,
        default_text: str = "",
        allow_slash: bool = True,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._allow_slash = allow_slash

        self.title_label = SubtitleLabel(title, self)
        self.line_edit = LineEdit(self)
        self.line_edit.setPlaceholderText(placeholder)
        self.line_edit.setText(default_text)
        self.line_edit.setClearButtonEnabled(True)
        self.line_edit.selectAll()

        self.error_label = CaptionLabel("", self)
        self.error_label.hide()

        self.viewLayout.addWidget(self.title_label)
        self.viewLayout.addWidget(self.line_edit)
        self.viewLayout.addWidget(self.error_label)

        self.yesButton.setText("确定")
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(360)
        self.line_edit.returnPressed.connect(self.yesButton.click)
        self.line_edit.setFocus()

    def validate(self) -> bool:
        value = self.line_edit.text().strip()
        p = current_palette()
        if not value:
            self.error_label.setText("输入内容不能为空")
            self.error_label.setStyleSheet(f"color: {p.error};")
            self.error_label.show()
            return False
        if not self._allow_slash and ("/" in value or "\\" in value):
            self.error_label.setText("名称不能包含 / 或 \\ 字符")
            self.error_label.setStyleSheet(f"color: {p.error};")
            self.error_label.show()
            return False
        self.error_label.hide()
        return True

    def get_text(self) -> str:
        return self.line_edit.text().strip()


def make_input_dialog(
    parent: Optional[QWidget],
    title: str,
    placeholder: str = "请输入内容",
    default_text: str = "",
    allow_slash: bool = True,
) -> Optional[str]:
    """Display a Fluent text input modal and return stripped text or None if cancelled."""
    dialog = _TextInputDialog(title, placeholder, default_text, allow_slash=allow_slash, parent=parent)
    if dialog.exec():
        return dialog.get_text()
    return None
