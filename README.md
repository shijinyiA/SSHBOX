<div align="center">

<img src="./1.ico" alt="SSHBOX Logo" width="84" height="84" />

# SSHBOX · 锦衣的 SSH 工具箱

**WinUI 3 风格的轻量级 SSH 终端与 SFTP 文件管理桌面客户端**

基于 **PyQt5**、**PyQt-Fluent-Widgets** 与 **Paramiko** 构建，视觉与交互参考 [March7thAssistant](https://github.com/moesnow/March7thAssistant) 等优秀开源 Fluent 桌面项目。

[![Release](https://img.shields.io/github/v/release/shijinyiA/SSHBOX?style=flat-square&logo=github)](https://github.com/shijinyiA/SSHBOX/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/shijinyiA/SSHBOX/ci.yml?branch=main&style=flat-square&label=CI)](https://github.com/shijinyiA/SSHBOX/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![PyQt5](https://img.shields.io/badge/UI-PyQt--Fluent--Widgets-0078d4?style=flat-square)](https://github.com/zhiyiYo/PyQt-Fluent-Widgets)
[![License](https://img.shields.io/badge/License-MITNC--1.0-orange?style=flat-square)](./LICENSE)

</div>

---

## 核心特性

- **原汁原味的 WinUI 3 视觉体验**
  - 采用 `FluentWindow` + `FluentTitleBar` + `SmoothScrollArea` + `TabBar` + `MessageBoxBase` 体系。
  - 支持 **浅色 / 深色 / 跟随系统** 一键切换，内置 6 种预设强调色与自定义取色器。
  - 保留并升级 **自定义壁纸 + 缓存高斯模糊 + 毛玻璃遮罩浓度调节**，兼顾颜值与文字可读性。
  - 完整的高分屏（High-DPI）适配与清晰的中文字体呈现。
- **服务器管理仪表盘**
  - 卡片式服务器列表，支持关键字实时搜索、认证方式徽章与状态空视图。
  - 批量异步 TCP 延迟测速（兼容 IPv4 / IPv6），直观显示绿 / 黄 / 红延迟徽章。
  - 支持密码认证与多种 SSH 私钥认证（RSA / Ed25519 / ECDSA，支持加密私钥口令）。
  - 支持一键复制配置、双击快速连接、主机地址与端口隐私脱敏开关、JSON 导入/导出即时刷新。
- **交互式 PTY SSH 终端**
  - 真正的多标签交互式 `xterm-256color` PTY Shell，支持方向键、Tab 补全、Ctrl+C、CJK 中文输入法与窗口尺寸同步。
  - 内置流式 ANSI SGR 解析器，支持 16 色 / 256 色 / 真彩色与 OSC 标题序列过滤，不再破坏缩进与空格。
  - 实时系统摘要栏（CPU、核心数、准确的 `free -m` 内存占比、磁盘使用率、系统版本与运行时长）。
  - 支持 `Ctrl+Shift+C` / `Ctrl+V`、`Ctrl + 滚轮` 缩放字体与常用快捷命令。
- **异步队列化 SFTP 文件管理**
  - 主题自适应的 Fluent 文件树，展示名称、大小、修改时间与类型（正确解析符号链接目录）。
  - 全异步目录浏览 + 独立 SFTP 传输会话，支持多文件顺序上传/下载队列、进度条与取消操作。
  - 支持外部文件拖拽上传、安全递归删除目录、远端重命名、新建文件夹、复制路径与折叠/展开面板。

---

## 界面预览

| 服务器管理（浅色） | 服务器管理（深色） |
| :---: | :---: |
| ![服务器管理-浅色](./img/preview_servers_light.png) | ![服务器管理-深色](./img/preview_servers_dark.png) |

| 终端与 SFTP 工作区 | 设置页面 |
| :---: | :---: |
| ![终端与 SFTP 工作区](./img/preview_terminal_sftp.png) | ![设置页面](./img/preview_settings.png) |

| 自定义壁纸与毛玻璃遮罩 |
| :---: |
| ![自定义壁纸与毛玻璃遮罩](./img/preview_wallpaper.png) |

---

## 快速开始

### 方式一：下载预编译可执行文件（推荐 Windows 用户）

前往 [GitHub Releases](https://github.com/shijinyiA/SSHBOX/releases) 下载最新的 `SSHBOX-vX.Y.Z-windows-x64.exe`，双击即可运行（可使用同目录下的 `SHA256SUMS.txt` 校验文件完整性）。

### 方式二：从源码运行

```bash
git clone https://github.com/shijinyiA/SSHBOX.git
cd SSHBOX

# 建议创建虚拟环境
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

---

## 测试与打包

### 运行测试（本地 / CI）

```bash
pip install pytest
python -m py_compile *.py
pytest -v tests/
# 无桌面环境的 Linux 请使用：
xvfb-run -a pytest -v tests/
```

### 本地打包 Windows `.exe`

```powershell
pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed `
  --name "SSHBOX" `
  --icon "1.ico" `
  --add-data "1.ico;." `
  --add-data "hk4e_zh-cn.ttf;." `
  --collect-data qfluentwidgets `
  --hidden-import paramiko `
  --hidden-import cryptography `
  main.py
```

打包完成后，可执行文件位于 `dist/SSHBOX.exe`。应用运行时生成的 `servers.json` 与 `app_config.json` 会保存在可执行文件同目录（若目录只读，则自动回退到 `%APPDATA%\SSHBOX` 或 `~/.sshbox`）。

### GitHub Actions 自动发版

仓库已内置 [`.github/workflows/release.yml`](./.github/workflows/release.yml) 与 [`.github/workflows/ci.yml`](./.github/workflows/ci.yml)：

1. 推送以 `v` 开头的语义化标签即可自动构建 Windows x64 `.exe`、生成 `SHA256SUMS.txt` 并发布 GitHub Release（含自动生成的 Release Notes）：
   ```bash
   git tag v2.0.0
   git push origin v2.0.0
   ```
2. 包含 `-` 的标签（如 `v2.0.0-beta.1`）会自动标记为 **Pre-release**。
3. 也可在 GitHub 仓库的 **Actions → Release Windows Executable → Run workflow** 中手动触发（留空 `tag_name` 仅上传构建产物，填写 `tag_name` 则同时创建 Release）。

---

## 项目结构

| 文件 / 目录 | 说明 |
| --- | --- |
| `main.py` | 程序入口、`FluentWindow` 主窗口、壁纸模糊缓存与毛玻璃渲染 |
| `theme.py` | WinUI 3 设计令牌、PyInstaller 安全路径、容错配置管理 `AppSettings` 与公共组件 |
| `ansi.py` | 流式 ANSI / VT100 / SGR 转义序列解析器（16 / 256 / RGB 真彩） |
| `config.py` | `ServerConfig` 数据模型、原子持久化与 `MessageBoxBase` 服务器配置对话框 |
| `ssh.py` | SSH 多私钥认证、交互式 PTY Shell、线程安全 SFTP、延迟探测与系统信息采集 |
| `servers.py` | WinUI 3 卡片式服务器管理仪表盘（搜索、批量测速、副本、空状态） |
| `tabs.py` | 基于 Fluent `TabBar` 与唯一 `route_key` 的多标签会话工作区 |
| `terminal.py` | 支持 ANSI 色彩、IME 输入法与动态字号缩放的交互式终端界面 |
| `sftp.py` | 异步目录浏览、顺序传输队列与安全递归删除的 SFTP 面板 |
| `settings.py` | 平滑滚动设置界面（主题、强调色、壁纸/模糊/遮罩、终端、隐私、导入导出） |
| `title.py` | 基于 `FluentTitleBar` 的自定义标题栏（活跃会话徽章、快捷明暗切换） |
| `about.py` | 主题自适应作者信息卡片与圆形头像组件 |
| `tests/` | 单元测试与无头 Qt（`xvfb`）集成测试 |
| `.github/workflows/` | CI 自动测试与 Windows `.exe` 自动发版工作流 |
| `1.ico` / `hk4e_zh-cn.ttf` | 应用图标与中文字体资源 |

---

## 致谢

- [zhiyiYo/PyQt-Fluent-Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets) — 优秀的 Fluent Design Qt 组件库
- [moesnow/March7thAssistant](https://github.com/moesnow/March7thAssistant) — 优秀的 WinUI 3 桌面界面设计与排版参考
- [paramiko/paramiko](https://github.com/paramiko/paramiko) — 稳定的 Python SSHv2 / SFTP 协议实现

---

## 开源协议

本项目遵循 **MIT + NO CLAUDE License (MITNC-1.0)**，详情请参阅 [LICENSE](./LICENSE)。
