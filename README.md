<div align="center">

<img src="app_icon.png" width="96" alt="Aura Prism Logo" />

# Aura Prism v1.0

**流光歌词播放器、桌面歌词、任务栏歌词、迷你控件与听歌统计伴侣（Windows）**

[![Version](https://img.shields.io/badge/version-1.0-7c6ff7.svg)](#)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0284c7.svg)](#)

</div>

---

## 界面预览

### 主播放页（流光弥散背景 & 逐字双语歌词）
![主播放页](docs/screenshots/01_player.png)

### 桌面悬浮歌词
![桌面歌词](docs/screenshots/04_desktop_lyric.png)

### 任务栏歌词组件
![任务栏歌词](docs/screenshots/05_taskbar_lyric.png)

### 迷你胶囊控件
![迷你控件](docs/screenshots/06_capsule_player.png)

### 设置中心
![设置中心](docs/screenshots/02_settings.png)

### 听歌统计总结
![听歌统计](docs/screenshots/03_recap.png)

---

## 核心特性

- **系统媒体自动接管**：基于 Windows SMTC（`GlobalSystemMediaTransportControls`），自动识别主流播放器曲目、播放状态、进度与媒体控制能力。
- **多源歌词与逐字高亮**：支持网易云 / 酷狗等歌词检索、逐字歌词（YRC）与双语翻译歌词（tlyric）解析、本地 SQLite 缓存与自定义歌词偏移。
- **沉浸式流光播放页**：根据专辑封面动态提取主题色生成弥散背景与描边光效，支持逐字走字、梯度模糊、间奏等待动画、界面自适应缩放与全屏沉浸播放。
- **多形态悬浮组件**：
  - **桌面歌词**：透明置顶、双语显示、发光走字动画与位置锁定；
  - **任务栏歌词**：集成专辑封面、播控按钮、双语逐字歌词与频谱效果；
  - **迷你胶囊控件**：轻量桌面悬浮小窗，贴边吸附与自适应深浅对比度。
- **听歌统计总结**：本地 SQLite 记录每日有效收听足迹，按日期与媒体平台筛选展示累计时长、独立曲目数、常听歌手、专注时段与曲目榜单，支持导出足迹海报。
- **多套内置预设**：内置 `通用默认设置`、`类Apple Music`、`唱片机`、`大尺寸显示器`、`生动的歌词` 预设配置，可随时切换。

---

## 安装与使用

### 方式一：安装包（推荐）
前往本仓库 **[Releases](https://github.com/ThinkwithSeven/Aura-Prism/releases)** 页面下载 `AuraPrism_Setup.exe`（v1.0，约 128 MB），双击安装即可使用。

> 注：因安装包超过 GitHub 单文件 100 MB 限制，二进制产物托管于 GitHub Releases 而非源码树中。

### 方式二：本地构建
环境要求：Windows 10/11、Python 3.10+、PyInstaller、Microsoft Edge WebView2 Runtime。

```bat
build.bat
```

构建完成后，可执行文件与安装程序会输出至 `dist/` 目录：
- `AuraPrism.exe`（主播放页与后台桥接服务）
- `AuraPrismSettings.exe`（设置中心）
- `AuraPrismDesktopLyric.exe`（桌面歌词）
- `AuraPrismTaskbarLyric.exe`（任务栏歌词）
- `AuraPrismCapsulePlayer.exe`（迷你胶囊控件）
- `AuraPrismRecap.exe`（听歌统计）
- `AuraPrism_Setup.exe`（安装程序）

---

## 项目结构

```text
.
├── app_main.py               # 主播放页宿主与系统托盘
├── bridge.py                 # SMTC 监听、歌词检索、WebSocket 桥接与本地统计库
├── settings_main.py          # 设置中心宿主
├── desktop_main.py           # 桌面歌词宿主
├── taskbar_main.py           # 任务栏歌词宿主
├── capsule_window.py         # 迷你胶囊控件宿主
├── recap_window.py           # 听歌统计宿主
├── installer_main.py         # 安装程序入口
├── uninstaller_main.py       # 卸载程序入口
├── index.html                # 主播放页前端
├── settings.html             # 设置中心前端
├── desktop.html              # 桌面歌词前端
├── taskbar.html              # 任务栏歌词前端
├── capsule.html              # 迷你控件前端
├── recap.html                # 听歌统计前端
├── installer.html            # 安装界面前端
├── thefen_assets/            # 图标与默认素材
├── thefen_default_presets/   # 内置预设配置
├── docs/screenshots/         # 界面介绍截图
└── build.bat                 # PyInstaller 打包脚本
```

---

## 作者

**思考有七分**
