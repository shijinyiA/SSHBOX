"""SSH 连接管理、交互式 PTY Shell 与 SFTP 后台工作线程模块"""
import codecs
import os
import posixpath
import socket
import stat
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

import paramiko
from PyQt5.QtCore import QObject, QThread, pyqtSignal

from config import ServerConfig


class SSHClient(QObject):
    """线程安全的 SSH / PTY / SFTP 客户端封装"""

    connected = pyqtSignal()
    disconnected = pyqtSignal()
    output_received = pyqtSignal(str)
    error_occurred = pyqtSignal(str)

    def __init__(self, server: ServerConfig, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.server = server
        self.client: Optional[paramiko.SSHClient] = None
        self.sftp: Optional[paramiko.SFTPClient] = None
        self.shell_channel = None
        self.current_channel = None
        self._connected = False
        self._disconnect_emitted = False
        self._lock = threading.RLock()
        self._sftp_lock = threading.RLock()
        self._shell_lock = threading.RLock()
        self.hostname = ""
        self.current_path = "~"
        self.last_error = ""

    def connect(self) -> bool:
        """连接到 SSH 服务器，支持密码认证及多类型私钥认证。"""
        self.last_error = ""
        self._disconnect_emitted = False

        try:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

            connect_kwargs = {
                "hostname": self.server.host,
                "port": int(self.server.port),
                "username": self.server.username,
                "timeout": 10,
                "allow_agent": False,
                "look_for_keys": False,
            }

            if self.server.use_key:
                key_path = os.path.expanduser(self.server.key_file.strip()) if self.server.key_file else ""
                if not key_path or not os.path.exists(key_path):
                    msg = f"私钥文件不存在：{key_path or '(未选择)'}"
                    self.last_error = msg
                    self.error_occurred.emit(msg)
                    return False
                connect_kwargs["key_filename"] = key_path
                connect_kwargs["passphrase"] = self.server.password or None
            else:
                connect_kwargs["password"] = self.server.password

            client.connect(**connect_kwargs)

            transport = client.get_transport()
            if transport is not None:
                transport.set_keepalive(30)

            with self._lock:
                self.client = client
                self._connected = True

            # 获取远端主机名（失败时回退为配置主机地址）
            try:
                _, stdout, _ = client.exec_command("hostname", timeout=5)
                hostname = stdout.read().decode("utf-8", errors="replace").strip()
                self.hostname = hostname or self.server.host
            except Exception:
                self.hostname = self.server.host

            self.connected.emit()
            return True

        except paramiko.PasswordRequiredException:
            msg = "认证失败：私钥已加密，请在密钥口令中填写密码"
        except paramiko.AuthenticationException:
            msg = "认证失败：用户名、密码或私钥无效"
        except paramiko.SSHException as e:
            msg = f"SSH 错误：{e}"
        except (TimeoutError, socket.timeout):
            msg = f"连接超时：无法连接到 {self.server.host}:{self.server.port}"
        except OSError as e:
            err_text = str(e)
            if "No route to host" in err_text or "Network is unreachable" in err_text:
                msg = f"网络错误：无法访问 {self.server.host}"
            elif "Connection refused" in err_text:
                msg = f"连接被拒绝：请检查端口 {self.server.port} 是否开放"
            else:
                msg = f"连接错误：{err_text}"
        except Exception as e:
            err_text = str(e)
            if "timed out" in err_text.lower():
                msg = f"连接超时：请检查 {self.server.host}:{self.server.port} 是否可达"
            else:
                msg = f"连接失败：{err_text}"

        self.last_error = msg
        self.error_occurred.emit(msg)
        return False

    def disconnect(self) -> None:
        """幂等地断开连接并释放所有通道与客户端资源。"""
        with self._lock:
            was_connected = self._connected or self.client is not None
            already_emitted = self._disconnect_emitted
            self._connected = False
            self._disconnect_emitted = True
            shell = self.shell_channel
            self.shell_channel = None
            channel = self.current_channel
            self.current_channel = None
            sftp = self.sftp
            self.sftp = None
            client = self.client
            self.client = None

        for resource in (shell, channel, sftp, client):
            if resource is not None:
                try:
                    resource.close()
                except Exception:
                    pass

        if was_connected and not already_emitted:
            self.disconnected.emit()

    def is_connected(self) -> bool:
        """检查 SSH 会话及底层 Transport 是否仍处于活跃状态。"""
        with self._lock:
            if not self._connected or self.client is None:
                return False
            transport = self.client.get_transport()
            return transport is not None and transport.is_active()

    def execute_command(self, command: str, timeout: int = 30) -> Tuple[str, str]:
        """执行非交互命令并等待返回 (stdout, stderr)。"""
        if not self.is_connected():
            return "", "未连接到服务器"
        try:
            _, stdout, stderr = self.client.exec_command(command, timeout=timeout)
            output = stdout.read().decode("utf-8", errors="replace")
            error = stderr.read().decode("utf-8", errors="replace")
            return output, error
        except Exception as e:
            return "", str(e)

    def open_shell(self, cols: int = 100, rows: int = 30):
        """打开交互式 xterm-256color PTY Shell 通道。"""
        if not self.is_connected():
            return None
        try:
            with self._shell_lock:
                channel = self.client.invoke_shell(
                    term="xterm-256color",
                    width=max(20, int(cols)),
                    height=max(5, int(rows)),
                )
                channel.settimeout(0.05)
                self.shell_channel = channel
                return channel
        except Exception as e:
            self.error_occurred.emit(f"打开终端会话失败：{e}")
            return None

    def send_shell_input(self, data: str) -> bool:
        """线程安全地向交互式 Shell 写入 UTF-8 数据。"""
        with self._shell_lock:
            channel = self.shell_channel
        if channel is None or channel.closed:
            return False
        try:
            channel.sendall(data.encode("utf-8"))
            return True
        except Exception:
            return False

    def resize_shell(self, cols: int, rows: int) -> None:
        """通知远端 PTY 调整终端窗口行列尺寸。"""
        with self._shell_lock:
            channel = self.shell_channel
        if channel is None or channel.closed:
            return
        try:
            channel.resize_pty(width=max(20, int(cols)), height=max(5, int(rows)))
        except Exception:
            pass

    def get_sftp(self) -> Optional[paramiko.SFTPClient]:
        """获取线程锁保护的共享 SFTP 会话（用于轻量元数据操作）。"""
        if not self.is_connected():
            return None
        with self._sftp_lock:
            try:
                if self.sftp is None:
                    self.sftp = self.client.open_sftp()
                return self.sftp
            except Exception as e:
                self.error_occurred.emit(f"打开 SFTP 失败：{e}")
                return None

    def open_sftp_session(self) -> Optional[paramiko.SFTPClient]:
        """打开独立的 SFTP 会话（用于后台文件传输，避免与浏览操作争抢通道）。"""
        if not self.is_connected():
            return None
        try:
            return self.client.open_sftp()
        except Exception as e:
            self.error_occurred.emit(f"创建 SFTP 传输会话失败：{e}")
            return None

    def get_home_dir(self) -> str:
        """获取当前登录用户的远端主目录。"""
        with self._sftp_lock:
            sftp = self.get_sftp()
            if not sftp:
                return "/"
            try:
                home = sftp.normalize(".")
                return home or "/"
            except Exception:
                return "/"

    def list_dir(self, path: str) -> Tuple[List[Dict], Optional[str]]:
        """列出远端目录，返回 (entries, error_message)。正确解析符号链接目录。"""
        with self._sftp_lock:
            sftp = self.get_sftp()
            if not sftp:
                return [], "SSH 连接已断开或无法打开 SFTP"

            try:
                norm_path = posixpath.normpath(path) if path else "/"
                attrs = sftp.listdir_attr(norm_path)
                entries: List[Dict] = []
                for attr in attrs:
                    mode = attr.st_mode or 0
                    is_link = stat.S_ISLNK(mode)
                    is_dir = stat.S_ISDIR(mode)
                    size = int(attr.st_size or 0)
                    mtime = int(attr.st_mtime or 0)

                    if is_link:
                        full_path = posixpath.join(norm_path, attr.filename)
                        try:
                            target_stat = sftp.stat(full_path)
                            is_dir = stat.S_ISDIR(target_stat.st_mode or 0)
                            if not is_dir:
                                size = int(target_stat.st_size or size)
                        except OSError:
                            # 断链保留为文件项显示，不中断整个目录加载
                            is_dir = False

                    entries.append({
                        "name": attr.filename,
                        "is_dir": is_dir,
                        "is_link": is_link,
                        "size": size,
                        "mtime": mtime,
                        "mode_str": stat.filemode(mode),
                    })

                entries.sort(key=lambda item: (not item["is_dir"], item["name"].lower()))
                return entries, None
            except Exception as e:
                return [], f"列出目录失败：{e}"

    def rename(self, old_path: str, new_path: str) -> Tuple[bool, str]:
        """重命名远端文件或目录。"""
        with self._sftp_lock:
            sftp = self.get_sftp()
            if not sftp:
                return False, "SSH 连接已断开"
            try:
                sftp.rename(old_path, new_path)
                return True, ""
            except Exception as e:
                return False, f"重命名失败：{e}"

    def mkdir(self, path: str) -> Tuple[bool, str]:
        """创建远端目录。"""
        with self._sftp_lock:
            sftp = self.get_sftp()
            if not sftp:
                return False, "SSH 连接已断开"
            try:
                sftp.mkdir(path)
                return True, ""
            except Exception as e:
                return False, f"创建目录失败：{e}"

    def remove_file(self, path: str) -> Tuple[bool, str]:
        """删除远端文件。"""
        with self._sftp_lock:
            sftp = self.get_sftp()
            if not sftp:
                return False, "SSH 连接已断开"
            try:
                sftp.remove(path)
                return True, ""
            except Exception as e:
                return False, f"删除文件失败：{e}"

    def remove_recursive(self, path: str, is_dir: Optional[bool] = None) -> Tuple[bool, str]:
        """递归删除远端文件或非空目录。符号链接直接 unlink，不穿透删除目标目录。"""
        with self._sftp_lock:
            sftp = self.get_sftp()
            if not sftp:
                return False, "SSH 连接已断开"

            def _remove_node(target: str, known_dir: Optional[bool]) -> None:
                lstat_attr = sftp.lstat(target)
                mode = lstat_attr.st_mode or 0
                if stat.S_ISLNK(mode):
                    sftp.remove(target)
                    return

                target_is_dir = stat.S_ISDIR(mode) if known_dir is None else (known_dir and stat.S_ISDIR(mode))
                if target_is_dir:
                    for child in sftp.listdir_attr(target):
                        child_path = posixpath.join(target, child.filename)
                        child_mode = child.st_mode or 0
                        if stat.S_ISLNK(child_mode):
                            sftp.remove(child_path)
                        else:
                            _remove_node(child_path, stat.S_ISDIR(child_mode))
                    sftp.rmdir(target)
                else:
                    sftp.remove(target)

            try:
                _remove_node(path, is_dir)
                return True, ""
            except Exception as e:
                return False, f"删除失败：{e}"


class SSHConnectWorker(QThread):
    """异步 SSH 连接工作线程"""

    connected = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, ssh_client: SSHClient, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.ssh_client = ssh_client

    def run(self) -> None:
        if self.ssh_client.connect():
            self.connected.emit()
        else:
            self.failed.emit(self.ssh_client.last_error or "连接失败")


class SSHShellWorker(QThread):
    """读取交互式 PTY Shell 输出的工作线程，使用增量 UTF-8 解码防止中文截断乱码。"""

    output_ready = pyqtSignal(str)
    session_closed = pyqtSignal()

    def __init__(self, channel, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.channel = channel
        self._stop_requested = False

    def run(self) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while not self._stop_requested:
                if self.channel is None or self.channel.closed:
                    break

                received = False
                if self.channel.recv_ready():
                    chunk = self.channel.recv(4096)
                    if not chunk:
                        break
                    text = decoder.decode(chunk, final=False)
                    if text:
                        self.output_ready.emit(text)
                    received = True

                if self.channel.recv_stderr_ready():
                    err_chunk = self.channel.recv_stderr(4096)
                    if err_chunk:
                        text = decoder.decode(err_chunk, final=False)
                        if text:
                            self.output_ready.emit(text)
                    received = True

                if self.channel.exit_status_ready() and not self.channel.recv_ready() and not self.channel.recv_stderr_ready():
                    break

                if not received:
                    time.sleep(0.02)

            tail = decoder.decode(b"", final=True)
            if tail and not self._stop_requested:
                self.output_ready.emit(tail)
        except Exception:
            pass
        finally:
            if not self._stop_requested:
                self.session_closed.emit()

    def stop(self) -> None:
        self._stop_requested = True
        if self.channel is not None:
            try:
                self.channel.close()
            except Exception:
                pass


class SFTPListWorker(QThread):
    """异步 SFTP 目录列表加载线程"""

    listed = pyqtSignal(int, str, list)
    failed = pyqtSignal(int, str, str)

    def __init__(self, ssh_client: SSHClient, path: str, request_id: int, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.ssh_client = ssh_client
        self.path = path
        self.request_id = request_id
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        target_path = self.path
        if target_path == "~":
            target_path = self.ssh_client.get_home_dir()
        if self._cancelled:
            return
        entries, err = self.ssh_client.list_dir(target_path)
        if self._cancelled:
            return
        if err is not None:
            self.failed.emit(self.request_id, target_path, err)
        else:
            self.listed.emit(self.request_id, posixpath.normpath(target_path), entries)


class FileTransferWorker(QThread):
    """使用独立 SFTP 会话执行上传或下载的工作线程"""

    progress = pyqtSignal(int, int)
    finished_signal = pyqtSignal(bool, str)

    def __init__(
        self,
        ssh_client: SSHClient,
        local_path: str,
        remote_path: str,
        is_upload: bool,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self.ssh_client = ssh_client
        self.local_path = local_path
        self.remote_path = remote_path
        self.is_upload = is_upload
        self._cancelled = False
        self._sftp: Optional[paramiko.SFTPClient] = None

    def cancel(self) -> None:
        self._cancelled = True
        if self._sftp is not None:
            try:
                self._sftp.close()
            except Exception:
                pass

    def run(self) -> None:
        sftp = self.ssh_client.open_sftp_session()
        if sftp is None:
            self.finished_signal.emit(False, "无法创建 SFTP 传输会话")
            return

        self._sftp = sftp
        last_emit = 0.0

        def progress_callback(transferred: int, total: int) -> None:
            nonlocal last_emit
            if self._cancelled:
                raise InterruptedError("传输已取消")
            now = time.monotonic()
            if transferred >= total or now - last_emit >= 0.05:
                last_emit = now
                self.progress.emit(int(transferred), int(total))

        try:
            if self.is_upload:
                sftp.put(self.local_path, self.remote_path, callback=progress_callback)
            else:
                sftp.get(self.remote_path, self.local_path, callback=progress_callback)
            if self._cancelled:
                self.finished_signal.emit(False, "传输已取消")
            else:
                self.finished_signal.emit(True, "传输完成")
        except InterruptedError:
            self.finished_signal.emit(False, "传输已取消")
        except Exception as e:
            if self._cancelled:
                self.finished_signal.emit(False, "传输已取消")
            else:
                self.finished_signal.emit(False, str(e))
        finally:
            try:
                sftp.close()
            except Exception:
                pass
            self._sftp = None


class PingWorker(QThread):
    """异步 TCP 延迟探测线程（兼容 IPv4 与 IPv6）"""

    ping_result = pyqtSignal(str, int)  # server_id, latency_ms (-1 表示超时/失败)

    def __init__(self, server_id: str, host: str, port: int, timeout: float = 3.0, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.server_id = server_id
        self.host = host
        self.port = int(port)
        self.timeout = timeout

    def run(self) -> None:
        try:
            start = time.monotonic()
            with socket.create_connection((self.host, self.port), timeout=self.timeout):
                latency = int((time.monotonic() - start) * 1000)
                self.ping_result.emit(self.server_id, max(1, latency))
        except Exception:
            self.ping_result.emit(self.server_id, -1)


def parse_system_info_output(raw: str) -> Dict[str, str]:
    """解析单次远端采集命令输出的系统信息字段（供测试与 Worker 共用）。"""
    info = {
        "cpu": "未知",
        "cores": "",
        "memory_total": "?",
        "memory_used": "?",
        "memory_percent": "?",
        "disk_total": "?",
        "disk_used": "?",
        "disk_percent": "?",
        "os": "未知",
        "uptime": "未知",
    }

    current_key = None
    for line in raw.splitlines():
        if line.startswith("__KEY:") and line.endswith("__"):
            current_key = line[6:-2].strip()
            continue
        if current_key is None:
            continue
        val = line.strip()
        if not val:
            continue

        if current_key == "CPU" and info["cpu"] == "未知":
            info["cpu"] = val
        elif current_key == "CORES":
            info["cores"] = val
        elif current_key == "MEM":
            parts = val.split()
            if len(parts) >= 2:
                try:
                    total_mb = float(parts[0])
                    used_mb = float(parts[1])
                    if total_mb > 0:
                        pct = (used_mb / total_mb) * 100.0
                        info["memory_percent"] = f"{pct:.1f}%"
                        if total_mb >= 1024:
                            info["memory_total"] = f"{total_mb / 1024:.1f} GiB"
                            info["memory_used"] = f"{used_mb / 1024:.1f} GiB"
                        else:
                            info["memory_total"] = f"{int(total_mb)} MiB"
                            info["memory_used"] = f"{int(used_mb)} MiB"
                except ValueError:
                    pass
        elif current_key == "DISK":
            parts = val.split()
            if len(parts) >= 3:
                info["disk_total"] = parts[0]
                info["disk_used"] = parts[1]
                info["disk_percent"] = parts[2]
        elif current_key == "OS" and info["os"] == "未知":
            info["os"] = val.strip('"')
        elif current_key == "UPTIME" and info["uptime"] == "未知":
            info["uptime"] = val[3:].strip() if val.startswith("up ") else val

    return info


class SystemInfoWorker(QThread):
    """单次远端命令高效采集服务器系统摘要信息（修复 free -h 单位混算 bug）。"""

    info_ready = pyqtSignal(dict)

    _COLLECT_CMD = (
        "LC_ALL=C sh -c '"
        "echo __KEY:CPU__; "
        "grep -m1 \"model name\" /proc/cpuinfo 2>/dev/null | cut -d: -f2; "
        "echo __KEY:CORES__; "
        "nproc 2>/dev/null || grep -c ^processor /proc/cpuinfo 2>/dev/null; "
        "echo __KEY:MEM__; "
        "free -m 2>/dev/null | awk \"NR==2{print \\$2, \\$3}\"; "
        "echo __KEY:DISK__; "
        "df -h / 2>/dev/null | awk \"NR==2{print \\$2, \\$3, \\$5}\"; "
        "echo __KEY:OS__; "
        "(grep ^PRETTY_NAME= /etc/os-release 2>/dev/null | cut -d= -f2- | tr -d \"\\\"\") || uname -sr; "
        "echo __KEY:UPTIME__; "
        "uptime -p 2>/dev/null || uptime"
        "'"
    )

    def __init__(self, ssh_client: SSHClient, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.ssh_client = ssh_client
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        if self._cancelled or not self.ssh_client.is_connected():
            return
        output, _ = self.ssh_client.execute_command(self._COLLECT_CMD, timeout=10)
        if self._cancelled:
            return
        self.info_ready.emit(parse_system_info_output(output))
