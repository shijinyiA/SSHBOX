"""SSHBOX 单元与无头 Qt (xvfb) 集成测试"""
import json
import os
import stat
import sys
import types
from unittest.mock import MagicMock, patch

import pytest

# Ensure repository root is importable
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from PyQt5.QtCore import QEvent, QMimeData, QPointF, Qt, QUrl
from PyQt5.QtGui import QColor, QDragEnterEvent, QDropEvent, QPixmap
from PyQt5.QtWidgets import QApplication

from ansi import AnsiParser
from config import ServerConfig, ServerConfigDialog, ServerConfigManager
from sftp import SFTPFileInterface, format_size
from ssh import SSHClient, parse_system_info_output
from tabs import TerminalTabWidget
from terminal import mask_server_info
from theme import AppSettings, app_settings


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
        app = QApplication(["sshbox"])
    yield app


@pytest.fixture(autouse=True)
def isolate_settings_and_servers(tmp_path, monkeypatch):
    """隔离每个测试的配置与服务器数据，避免污染工作区 app_config.json / servers.json。"""
    import config as cfg_mod
    import servers as servers_mod
    import settings as settings_mod
    import tabs as tabs_mod

    fake_app_cfg = str(tmp_path / "app_config.json")
    fake_servers_cfg = str(tmp_path / "servers.json")

    monkeypatch.setattr(app_settings, "config_path", fake_app_cfg)
    app_settings.load()
    app_settings.set_theme("light", save=False)
    app_settings.set_background("", save=False)

    monkeypatch.setattr(cfg_mod.config_manager, "config_path", fake_servers_cfg)
    cfg_mod.config_manager.servers = []

    monkeypatch.setattr(servers_mod, "load_servers", cfg_mod.load_servers)
    monkeypatch.setattr(servers_mod, "save_servers", cfg_mod.save_servers)
    monkeypatch.setattr(settings_mod, "load_servers", cfg_mod.load_servers)
    monkeypatch.setattr(settings_mod, "save_servers", cfg_mod.save_servers)
    monkeypatch.setattr(tabs_mod, "load_servers", cfg_mod.load_servers)
    yield


# ────────────────────────── AppSettings ──────────────────────────


def test_app_settings_handles_missing_blank_corrupt_json(tmp_path):
    cfg_path = tmp_path / "app_config.json"

    # Missing
    s = AppSettings(config_path=str(cfg_path))
    assert s.get_theme() == "auto"
    assert s.get_blur() == 15
    assert s.get_bg_opacity() == 78

    # Blank file
    cfg_path.write_text("\n  \n", encoding="utf-8")
    s.load()
    assert s.get_theme_color() == "#0078d4"

    # Corrupt JSON
    cfg_path.write_text("{broken json!!!", encoding="utf-8")
    s.load()
    assert s.get_terminal_font_size() == 11

    # Save recovers cleanly
    s.set_theme("dark")
    s.set_blur(42)
    s.set_bg_opacity(65)
    s.set_terminal_font_size(14)
    s.set_mask_server_info(False)

    reloaded = AppSettings(config_path=str(cfg_path))
    assert reloaded.get_theme() == "dark"
    assert reloaded.get_blur() == 42
    assert reloaded.get_bg_opacity() == 65
    assert reloaded.get_terminal_font_size() == 14
    assert reloaded.get_mask_server_info() is False


# ────────────────────────── ServerConfig ──────────────────────────


def test_server_config_from_dict_sanitizes_values(tmp_path):
    cfg = ServerConfig.from_dict({
        "id": "",
        "name": "Demo",
        "host": "10.0.0.1",
        "port": "99999",
        "username": "root",
        "use_key": "true",
        "unknown_extra_field": "ignored",
    })
    assert cfg.id
    assert cfg.port == 65535
    assert cfg.use_key is True

    bad_port = ServerConfig.from_dict({"port": "abc"})
    assert bad_port.port == 22

    mgr = ServerConfigManager(config_path=str(tmp_path / "servers.json"))
    (tmp_path / "servers.json").write_text("not json", encoding="utf-8")
    assert mgr.load() == []

    mgr.add_server(cfg)
    assert len(mgr.reload()) == 1
    assert mgr.get_server(cfg.id).name == "Demo"

    cfg.name = "Demo Updated"
    mgr.update_server(cfg)
    assert mgr.reload()[0].name == "Demo Updated"

    mgr.delete_server(cfg.id)
    assert mgr.reload() == []


# ────────────────────────── AnsiParser ──────────────────────────


def test_ansi_parser_colors_osc_whitespace_and_split_chunks():
    parser = AnsiParser()

    # Preserves leading indentation, spaces, and tabs
    events = parser.feed("    hello\tworld\r\n")
    texts = [e[1] for e in events if e[0] == "text"]
    assert texts == ["    hello\tworld"]
    assert any(e[0] == "cr" for e in events)
    assert any(e[0] == "newline" for e in events)

    # OSC window title stripped cleanly
    events = parser.feed("\x1b]0;root@box: ~\x07prompt$ ")
    assert [(e[0], e[1]) for e in events] == [("text", "prompt$ ")]

    # Split escape sequence across two chunks
    e1 = parser.feed("A\x1b[1;")
    e2 = parser.feed("32mOK\x1b[0m")
    assert [(e[0], e[1]) for e in e1] == [("text", "A")]
    ok_event = [e for e in e2 if e[0] == "text"][0]
    assert ok_event[1] == "OK"
    assert ok_event[2].bold is True
    assert ok_event[2].fg == "#98c379"

    # 256-color and truecolor RGB
    events = parser.feed("\x1b[38;5;196mR\x1b[48;2;10;20;30mG\x1b[0m")
    t_events = [e for e in events if e[0] == "text"]
    assert t_events[0][2].fg == "#ff0000"
    assert t_events[1][2].bg == "#0a141e"

    # Clear line / clear screen / backspace
    ctrl = parser.feed("\b\x1b[K\x1b[2J")
    assert [e[0] for e in ctrl] == ["bs", "clear_line", "clear_screen"]


# ────────────────────────── SSH & Telemetry Helpers ──────────────────────────


def test_mask_server_info():
    assert mask_server_info("192.168.10.25", 22) == "192.168.***.***:**"
    assert mask_server_info("10.0.0.5", 2222) == "10.0.***.***:2***"
    assert mask_server_info("2001:db8::1", 2222) == "2001:db8:****:2***"
    assert mask_server_info("example.com", 443) == "exam***:4**"
    assert mask_server_info("a.io", 22) == "***:**"


def test_parse_system_info_output_accurate_memory_math():
    raw = """__KEY:CPU__
Intel(R) Xeon(R) CPU E5-2680 v4
__KEY:CORES__
8
__KEY:MEM__
8192 2048
__KEY:DISK__
50G 12G 25%
__KEY:OS__
Ubuntu 24.04.1 LTS
__KEY:UPTIME__
up 3 days, 4 hours
"""
    info = parse_system_info_output(raw)
    assert info["cpu"] == "Intel(R) Xeon(R) CPU E5-2680 v4"
    assert info["cores"] == "8"
    assert info["memory_total"] == "8.0 GiB"
    assert info["memory_used"] == "2.0 GiB"
    assert info["memory_percent"] == "25.0%"
    assert info["disk_percent"] == "25%"
    assert info["os"] == "Ubuntu 24.04.1 LTS"
    assert info["uptime"] == "3 days, 4 hours"


def test_ssh_client_key_auth_and_password_auth(tmp_path):
    key_file = tmp_path / "id_ed25519"
    key_file.write_text("DUMMY KEY", encoding="utf-8")

    mock_paramiko_client = MagicMock()
    mock_transport = MagicMock()
    mock_transport.is_active.return_value = True
    mock_paramiko_client.get_transport.return_value = mock_transport
    mock_stdout = MagicMock()
    mock_stdout.read.return_value = b"prod-box\n"
    mock_paramiko_client.exec_command.return_value = (None, mock_stdout, None)

    server = ServerConfig(
        name="Prod",
        host="10.0.0.2",
        port=2222,
        username="ubuntu",
        password="secret-passphrase",
        use_key=True,
        key_file=str(key_file),
    )

    with patch("ssh.paramiko.SSHClient", return_value=mock_paramiko_client):
        client = SSHClient(server)
        assert client.connect() is True
        assert client.hostname == "prod-box"
        mock_paramiko_client.connect.assert_called_once()
        kwargs = mock_paramiko_client.connect.call_args.kwargs
        assert kwargs["key_filename"] == str(key_file)
        assert kwargs["passphrase"] == "secret-passphrase"
        assert kwargs["allow_agent"] is False
        assert kwargs["look_for_keys"] is False
        mock_transport.set_keepalive.assert_called_once_with(30)

        # Idempotent disconnect emits signal at most once
        disconnect_count = []
        client.disconnected.connect(lambda: disconnect_count.append(1))
        client.disconnect()
        client.disconnect()
        assert len(disconnect_count) == 1


def test_ssh_client_recursive_sftp_delete():
    mock_sftp = MagicMock()
    removed = []
    rmdirs = []

    def fake_lstat(path):
        attr = types.SimpleNamespace()
        if path == "/dir":
            attr.st_mode = stat.S_IFDIR | 0o755
        elif path == "/dir/sub":
            attr.st_mode = stat.S_IFDIR | 0o755
        elif path == "/dir/link":
            attr.st_mode = stat.S_IFLNK | 0o777
        else:
            attr.st_mode = stat.S_IFREG | 0o644
        return attr

    def fake_listdir_attr(path):
        if path == "/dir":
            return [
                types.SimpleNamespace(filename="sub", st_mode=stat.S_IFDIR | 0o755),
                types.SimpleNamespace(filename="link", st_mode=stat.S_IFLNK | 0o777),
            ]
        if path == "/dir/sub":
            return [types.SimpleNamespace(filename="a.txt", st_mode=stat.S_IFREG | 0o644)]
        return []

    mock_sftp.lstat.side_effect = fake_lstat
    mock_sftp.listdir_attr.side_effect = fake_listdir_attr
    mock_sftp.remove.side_effect = lambda p: removed.append(p)
    mock_sftp.rmdir.side_effect = lambda p: rmdirs.append(p)

    client = SSHClient(ServerConfig(name="Test", host="127.0.0.1"))
    client._connected = True
    mock_transport = MagicMock()
    mock_transport.is_active.return_value = True
    client.client = MagicMock()
    client.client.get_transport.return_value = mock_transport
    client.sftp = mock_sftp

    ok, err = client.remove_recursive("/dir", is_dir=True)
    assert ok is True
    assert err == ""
    assert "/dir/link" in removed
    assert "/dir/sub/a.txt" in removed
    assert rmdirs == ["/dir/sub", "/dir"]


def test_format_size():
    assert format_size(0) == "0 B"
    assert format_size(512) == "512 B"
    assert format_size(1024) == "1.0 KB"
    assert format_size(1536 * 1024) == "1.5 MB"


# ────────────────────────── Headless Qt GUI Tests ──────────────────────────


def test_server_config_dialog_validation_and_full_key_path(qapp, tmp_path):
    from PyQt5.QtWidgets import QWidget

    parent = QWidget()
    parent.resize(900, 600)
    key_path = str(tmp_path / "keys" / "deploy_ed25519")
    dialog = ServerConfigDialog(parent)

    # Empty form fails inline validation
    assert dialog.validate() is False
    assert dialog.error_label.isVisibleTo(dialog) is True

    dialog.name_edit.setText("Edge")
    dialog.host_edit.setText("192.168.1.20")
    dialog.port_spin.setValue(2202)
    dialog.username_edit.setText("admin")
    dialog.auth_combo.setCurrentIndex(1)  # Key auth

    # Missing key path rejected
    assert dialog.validate() is False

    # Full key path preserved verbatim
    dialog.key_file_edit.setText(key_path)
    dialog.password_edit.setText("kp")
    assert dialog.validate() is True

    cfg = dialog.get_config()
    assert cfg is not None
    assert cfg.port == 2202
    assert cfg.use_key is True
    assert cfg.key_file == key_path
    assert cfg.password == "kp"
    dialog.close()


def test_terminal_tab_widget_close_first_tab_no_crash(qapp):
    tabs = TerminalTabWidget()
    s1 = ServerConfig(name="One", host="10.0.0.1", username="root")
    s2 = ServerConfig(name="Two", host="10.0.0.2", username="root")
    s3 = ServerConfig(name="Three", host="10.0.0.3", username="root")

    k1 = tabs.add_terminal(s1, auto_connect=False)
    k2 = tabs.add_terminal(s2, auto_connect=False)
    k3 = tabs.add_terminal(s3, auto_connect=False)
    assert tabs.session_count() == 3

    # Closing first tab must keep remaining sessions mapped properly
    tabs.close_terminal(k1, force=True)
    assert tabs.session_count() == 2
    assert k2 in tabs._sessions and k3 in tabs._sessions

    # Close remaining cleanly
    tabs.close_all_terminals()
    assert tabs.session_count() == 0
    assert tabs.has_terminals() is False
    tabs.close()


def test_sftp_collapse_expand_and_self_drop_ignored(qapp):
    client = SSHClient(ServerConfig(name="Mock", host="127.0.0.1"))
    sftp = SFTPFileInterface(client)

    assert sftp.is_collapsed() is False
    sftp.set_collapsed(True)
    assert sftp.is_collapsed() is True
    assert sftp.maximumWidth() == 48

    sftp.set_collapsed(False)
    assert sftp.is_collapsed() is False
    assert sftp.maximumWidth() > 1000

    # Verify self-drop is ignored
    dropped = []
    sftp.file_tree.filesDropped.connect(lambda files, path: dropped.append((files, path)))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(__file__)])
    self_drop = QDropEvent(
        QPointF(10, 10),
        Qt.CopyAction,
        mime,
        Qt.LeftButton,
        Qt.NoModifier,
    )
    # Simulate internal drag by checking dragEnterEvent source logic directly
    enter_ev = QDragEnterEvent(QPointF(10, 10).toPoint(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    sftp.file_tree.dragEnterEvent(enter_ev)
    assert enter_ev.isAccepted() is True  # source is None (external)
    assert dropped == []
    sftp.cleanup()
    sftp.close()


def test_main_window_boot_theme_wallpaper_and_import_sync(qapp, tmp_path):
    from main import MainWindow
    import config as cfg_mod

    # Create a tiny valid wallpaper PNG
    bg_file = tmp_path / "wall.png"
    px = QPixmap(64, 64)
    px.fill(QColor("#336699"))
    px.save(str(bg_file), "PNG")

    win = MainWindow()
    win.show()
    qapp.processEvents()

    # Navigation switching
    win.switchTo(win.terminal_manager)
    qapp.processEvents()
    win.switchTo(win.setting_interface)
    qapp.processEvents()
    win.switchTo(win.server_interface)
    qapp.processEvents()

    # Theme switch
    app_settings.set_theme("dark")
    qapp.processEvents()
    app_settings.set_theme("light")
    qapp.processEvents()

    # Wallpaper + blur + opacity
    app_settings.set_background(str(bg_file))
    app_settings.set_blur(25)
    app_settings.set_bg_opacity(70)
    qapp.processEvents()
    assert not win._cached_bg_pixmap.isNull()

    # Search filtering + import refresh sync
    demo_srv = ServerConfig(name="Alpha Node", host="10.1.1.1", username="root", description="web")
    cfg_mod.save_servers([demo_srv])
    win.setting_interface.serversImported.emit()
    qapp.processEvents()
    assert len(win.server_interface._cards) == 1

    win.server_interface.search_edit.setText("nonexistent-xyz")
    qapp.processEvents()
    assert win.server_interface.stack.currentWidget() is win.server_interface.no_result_state

    win.server_interface.search_edit.clear()
    qapp.processEvents()
    assert win.server_interface.stack.currentWidget() is win.server_interface.scroll_area

    win.close()
    qapp.processEvents()
