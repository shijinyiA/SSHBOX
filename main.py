"""SSHBOX - WinUI 3 风格 SSH 与 SFTP 桌面客户端主程序"""
import os
import sys

from PyQt5.QtCore import QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QApplication,
    QGraphicsBlurEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
)
from qfluentwidgets import FluentIcon as FIF, FluentWindow, InfoBar, InfoBarPosition, NavigationItemPosition, qconfig

from config import ServerConfig
from servers import ServerListWidget
from settings import SettingInterface
from tabs import TerminalTabWidget
from theme import APP_TITLE, app_settings, bind_widget_signal, current_palette, get_resource_path
from title import SSHTitleBar


def _apply_blur(pixmap: QPixmap, radius: float) -> QPixmap:
    """对缩放后的壁纸施加高斯模糊并裁掉透明羽化边缘。"""
    if radius <= 0.1 or pixmap.isNull():
        return pixmap

    pad = int(radius * 2) + 4
    w, h = pixmap.width(), pixmap.height()
    # 先外扩绘制以防止模糊边缘发灰或出现透明黑边
    padded = QPixmap(w + pad * 2, h + pad * 2)
    padded.fill(Qt.transparent)
    p = QPainter(padded)
    p.drawPixmap(pad, pad, pixmap)
    p.end()

    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(padded)
    blur = QGraphicsBlurEffect()
    blur.setBlurRadius(radius)
    blur.setBlurHints(QGraphicsBlurEffect.PerformanceHint)
    item.setGraphicsEffect(blur)
    scene.addItem(item)

    result = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    result.fill(Qt.transparent)
    rp = QPainter(result)
    rp.setRenderHint(QPainter.SmoothPixmapTransform)
    scene.render(rp, source=QRectF(padded.rect().adjusted(pad, pad, -pad, -pad)))
    rp.end()
    return QPixmap.fromImage(result)


class MainWindow(FluentWindow):
    """基于 FluentWindow 的 WinUI 3 主窗口，支持缓存壁纸、毛玻璃遮罩与无泄漏缩放。"""

    def __init__(self):
        super().__init__()
        self._source_bg_path = ""
        self._source_pixmap = QPixmap()
        self._cached_bg_pixmap = QPixmap()
        self._cached_bg_key = None

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(90)
        self._resize_timer.timeout.connect(self._rebuild_background_cache)

        self._init_window()
        self._init_interfaces()
        self._init_navigation()
        self._connect_signals()
        self._refresh_background_state()

    def _init_window(self) -> None:
        self.setTitleBar(SSHTitleBar(self))
        self.setWindowTitle(f"{APP_TITLE} - 锦衣的SSH工具箱")

        icon_path = get_resource_path("1.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self.resize(1280, 760)
        self.setMinimumSize(900, 600)

        # 居中显示
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
            self.move(max(geo.x(), x), max(geo.y(), y))

    def _init_interfaces(self) -> None:
        self.server_interface = ServerListWidget(self)
        self.terminal_manager = TerminalTabWidget(self)
        self.setting_interface = SettingInterface(self)

    def _init_navigation(self) -> None:
        # 设为透明，使底层 WinUI 3 背景或自定义毛玻璃壁纸完整透出
        self.addSubInterface(self.server_interface, FIF.IOT, "服务器", isTransparent=True)
        self.addSubInterface(self.terminal_manager, FIF.COMMAND_PROMPT, "终端", isTransparent=True)
        self.navigationInterface.addSeparator(NavigationItemPosition.BOTTOM)
        self.addSubInterface(
            self.setting_interface,
            FIF.SETTING,
            "设置",
            position=NavigationItemPosition.BOTTOM,
            isTransparent=True,
        )
        self.navigationInterface.setExpandWidth(220)
        self.navigationInterface.setReturnButtonVisible(False)

    def _connect_signals(self) -> None:
        self.server_interface.connectRequested.connect(self.connect_to_server)
        self.setting_interface.serversImported.connect(self.server_interface.reload_servers)
        self.setting_interface.backgroundChanged.connect(lambda _p: self._refresh_background_state())
        self.terminal_manager.openServersRequested.connect(lambda: self.switchTo(self.server_interface))
        self.terminal_manager.sessionCountChanged.connect(self.titleBar.set_session_count)
        bind_widget_signal(self, app_settings.backgroundChanged, "_refresh_background_state")
        bind_widget_signal(self, app_settings.themeChanged, "_on_theme_updated")
        bind_widget_signal(self, qconfig.themeChanged, "_on_theme_updated")

    def _on_theme_updated(self, *_) -> None:
        self.update()

    def connect_to_server(self, server: ServerConfig) -> None:
        self.terminal_manager.add_terminal(server, auto_connect=True)
        self.switchTo(self.terminal_manager)
        InfoBar.info(
            "正在连接",
            f"正在打开 {server.name or server.host} 的终端会话...",
            parent=self,
            position=InfoBarPosition.TOP,
        )

    def _has_valid_background(self) -> bool:
        path = app_settings.get_background()
        return bool(path and os.path.isfile(path))

    def _refresh_background_state(self) -> None:
        bg_path = app_settings.get_background()
        if bg_path and os.path.isfile(bg_path):
            if bg_path != self._source_bg_path:
                loaded = QPixmap(bg_path)
                if not loaded.isNull():
                    self._source_bg_path = bg_path
                    self._source_pixmap = loaded
                    self._cached_bg_key = None
                else:
                    self._source_bg_path = ""
                    self._source_pixmap = QPixmap()
                    self._cached_bg_pixmap = QPixmap()
                    self._cached_bg_key = None
            self.setMicaEffectEnabled(False)
            self._rebuild_background_cache()
        else:
            self._source_bg_path = ""
            self._source_pixmap = QPixmap()
            self._cached_bg_pixmap = QPixmap()
            self._cached_bg_key = None
            self.setMicaEffectEnabled(True)
        self.update()

    def _rebuild_background_cache(self) -> None:
        if self._source_pixmap.isNull() or self.width() <= 0 or self.height() <= 0:
            self._cached_bg_pixmap = QPixmap()
            self._cached_bg_key = None
            return

        blur_val = app_settings.get_blur()
        cache_key = (self._source_bg_path, self.width(), self.height(), blur_val)
        if cache_key == self._cached_bg_key and not self._cached_bg_pixmap.isNull():
            return

        scaled = self._source_pixmap.scaled(
            self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
        )
        # 居中裁切到窗口尺寸，确保铺满且不变形
        x = max(0, (scaled.width() - self.width()) // 2)
        y = max(0, (scaled.height() - self.height()) // 2)
        cropped = scaled.copy(x, y, self.width(), self.height())

        if blur_val > 0:
            radius = blur_val * 0.35
            cropped = _apply_blur(cropped, radius)

        self._cached_bg_pixmap = cropped
        self._cached_bg_key = cache_key
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._source_pixmap.isNull():
            self._resize_timer.start()

    def paintEvent(self, event) -> None:
        if not self._cached_bg_pixmap.isNull():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawPixmap(self.rect(), self._cached_bg_pixmap)

            # 主题感知毛玻璃遮罩，保障壁纸美感与卡片文字高对比度
            p = current_palette()
            scrim_alpha = int(round(app_settings.get_bg_opacity() * 255 / 100))
            r, g, b = p.scrim_rgb
            painter.fillRect(self.rect(), QColor(r, g, b, max(50, min(255, scrim_alpha))))
            painter.end()
            return

        super().paintEvent(event)

    def closeEvent(self, event) -> None:
        """退出前优雅停止所有终端会话、SFTP 传输与测速线程。"""
        try:
            self.terminal_manager.close_all_terminals()
            self.server_interface.cleanup()
        except Exception:
            pass
        super().closeEvent(event)


def create_application(argv=None) -> QApplication:
    """初始化 High-DPI、字体、图标与主题配置。"""
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)

    app = QApplication(argv if argv is not None else sys.argv)

    font_path = get_resource_path("hk4e_zh-cn.ttf")
    if os.path.exists(font_path):
        font_id = QFontDatabase.addApplicationFont(font_path)
        if font_id != -1:
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                app.setFont(QFont(families[0], 10))

    icon_path = get_resource_path("1.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    app_settings.apply_theme()
    return app


def main() -> int:
    app = create_application(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())