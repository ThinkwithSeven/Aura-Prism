import ctypes
from ctypes import wintypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
ERROR_ALREADY_EXISTS = 183
_SETUP_MUTEX = kernel32.CreateMutexW(None, False, "Global\\AuraPrism_Setup_Mutex_v10")

if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
    def _find_installer_hwnd() -> int:
        h = user32.FindWindowW(None, "安装 Aura Prism 1.0")
        if h:
            return h
        found_h = 0
        def _enum_cb(hwnd, lparam):
            nonlocal found_h
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if "安装 Aura Prism" in buf.value:
                        found_h = hwnd
                        return False
            return True
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        return found_h

    for _ in range(40):
        target_hwnd = _find_installer_hwnd()
        if target_hwnd:
            user32.ShowWindow(target_hwnd, 9)  # SW_RESTORE
            user32.ShowWindow(target_hwnd, 5)  # SW_SHOW
            user32.SetForegroundWindow(target_hwnd)
            break
        time.sleep(0.1)
    os._exit(0)

LOG_FILE = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism", "installer_debug.log")

try:
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
except Exception:
    pass

def log_debug(msg):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass

def global_excepthook(exc_type, exc_value, exc_traceback):
    err = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    log_debug("FATAL UNCAUGHT EXCEPTION:\n" + err)
    sys.__excepthook__(exc_type, exc_value, exc_traceback)

sys.excepthook = global_excepthook

log_debug("=== Installer Process Starting ===")

import winreg
import zipfile
import webview

user32 = ctypes.windll.user32
dwmapi = getattr(ctypes.windll, "dwmapi", None)

try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

# 统一隔离安装程序的 WebView2 用户数据目录，杜绝与主程序产生并发文件锁冲突

import tempfile

APP_DATA_DIR = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism")

os.makedirs(APP_DATA_DIR, exist_ok=True)

SETUP_WV2_DIR = os.path.join(APP_DATA_DIR, "webview_data_installer")

os.makedirs(SETUP_WV2_DIR, exist_ok=True)

os.environ["WEBVIEW2_USER_DATA_FOLDER"] = SETUP_WV2_DIR

def get_installer_theme_and_accent():
    """读取用户配置的主题与强调色，初次安装或跟随系统时自动读取 Windows 系统设置"""
    cfg_file = os.path.join(os.getenv("LOCALAPPDATA", ""), "AuraPrism", "player_config.json")
    user_theme = "system"
    user_accent_mode = "system"
    user_custom_accent = ""

    if os.path.isfile(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                c = json.load(f)

            s = c.get("settings", c)
            user_theme = s.get("settingsTheme", "system")
            user_accent_mode = s.get("settingsAccentMode", "system")
            user_custom_accent = s.get("settingsCustomAccent", "")
        except Exception:
            pass

    sys_is_light = False

    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            sys_is_light = bool(val == 1)
    except Exception:
        sys_is_light = False

    if user_theme == "light":
        is_light = True
    elif user_theme == "dark":
        is_light = False
    else:
        is_light = sys_is_light

    if user_accent_mode == "custom" and user_custom_accent and user_custom_accent.startswith("#"):
        accent_hex = user_custom_accent
    else:
        accent_hex = ""

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
                val, _ = winreg.QueryValueEx(k, "AccentColor")
                r = val & 0xFF
                g = (val >> 8) & 0xFF
                b = (val >> 16) & 0xFF
                accent_hex = f"#{r:02x}{g:02x}{b:02x}"
        except Exception:
            pass

        if not accent_hex:
            accent_hex = "#0284c7" if is_light else "#52b7e8"

    return is_light, accent_hex

APP_NAME = "Aura Prism"
APP_VERSION = "1.0"
PUBLISHER = "思考有七分"
DEFAULT_INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA", "C:\\"), "Programs", "AuraPrism")

def get_resource_path(rel_path: str) -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, rel_path)

    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)

def _has_webview2_runtime() -> bool:
    """检测系统是否已安装 Microsoft Edge WebView2 Runtime (>= 86.0.622.0)"""
    guids = (
        "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",
        "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",
        "{65C35B14-6C1D-4122-AC46-7148CC9D6497}",
    )
    for g in guids:
        for root_hive, sub_paths in (
            (winreg.HKEY_CURRENT_USER, (rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{g}",)),
            (winreg.HKEY_LOCAL_MACHINE, (rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{g}", rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{g}")),
        ):
            for sp in sub_paths:
                try:
                    with winreg.OpenKey(root_hive, sp, 0, winreg.KEY_READ) as k:
                        pv, _ = winreg.QueryValueEx(k, "pv")
                        if parse_ver_tuple(str(pv)) >= (86, 0, 622, 0):
                            return True
                except Exception:
                    pass
    return False

def _ensure_webview2_runtime(progress_cb=None):
    """在缺少 WebView2 Runtime 的 Windows 10 环境自动静默安装官方 Evergreen 引导程序"""
    if _has_webview2_runtime():
        return True
    bootstrapper = os.path.join(tempfile.gettempdir(), "AuraPrism_MicrosoftEdgeWebview2Setup.exe")
    try:
        if progress_cb:
            progress_cb(90, "正在下载 Microsoft Edge WebView2 运行时组件...")
        import urllib.request
        req = urllib.request.Request(
            "https://go.microsoft.com/fwlink/p/?LinkId=2124703",
            headers={"User-Agent": "AuraPrismSetup/1.0"},
        )
        with urllib.request.urlopen(req, timeout=25) as resp, open(bootstrapper, "wb") as out_f:
            out_f.write(resp.read())
        if progress_cb:
            progress_cb(95, "正在安装 Microsoft Edge WebView2 运行时组件...")
        subprocess.run(
            [bootstrapper, "/silent", "/install"],
            capture_output=True,
            creationflags=0x08000000,
            timeout=180,
        )
    except Exception as ex:
        log_debug(f"WebView2 auto-install failed: {ex}")
    finally:
        try:
            if os.path.exists(bootstrapper):
                os.remove(bootstrapper)
        except Exception:
            pass
    ok = _has_webview2_runtime()
    if not ok:
        try:
            user32.MessageBoxW(
                0,
                "当前 Windows 10 系统未安装 Microsoft Edge WebView2 运行时，且自动安装未成功（请检查网络）。\n\n程序文件已安装完成，但运行 Aura Prism 界面需要 WebView2 运行时。\n请从微软官网下载安装 Evergreen Bootstrapper：\nhttps://developer.microsoft.com/microsoft-edge/webview2/",
                "需要 WebView2 运行时组件",
                0x00000030 | 0x00040000,
            )
        except Exception:
            pass
    return ok

def parse_ver_tuple(v_str: str) -> tuple:
    try:
        clean = "".join(c if (c.isdigit() or c == ".") else "" for c in str(v_str))
        parts = [int(x) for x in clean.split(".") if x != ""]
        return tuple(parts) if parts else (0, 0)
    except Exception:
        return (0, 0)

def get_installed_version(install_dir: str = "") -> str:
    for d in (install_dir, DEFAULT_INSTALL_DIR):
        if d and os.path.isdir(d):
            vf = os.path.join(d, "version.txt")

            if os.path.isfile(vf):
                try:
                    with open(vf, "r", encoding="utf-8") as f:
                        v = f.read().strip()

                    if v:
                        return v
                except Exception:
                    pass

    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\AuraPrism"

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as k:
            v, _ = winreg.QueryValueEx(k, "DisplayVersion")

            if v:
                return str(v).strip()
    except Exception:
        pass

    return ""

def create_shortcut(target_exe: str, shortcut_path: str, desc: str = "Aura Prism 1.0"):
    try:
        ps = (
            f"$ws = New-Object -ComObject WScript.Shell; "
            f"$s = $ws.CreateShortcut('{shortcut_path}'); "
            f"$s.TargetPath = '{target_exe}'; "
            f"$s.WorkingDirectory = '{os.path.dirname(target_exe)}'; "
            f"$s.Description = '{desc}'; "
            f"$s.Save()"
        )
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], creationflags=0x08000000)
    except Exception:
        pass

def ensure_all_processes_terminated_sync(target_install_dir: str):
    """快速、安全地彻底终止主程序及所有关联进程，避免杀死 WebView2 共享宿主导致向导黑屏"""
    all_proc_names = [
        "AuraPrism.exe",
        "AuraPrismSettings.exe",
        "AuraPrismDesktopLyric.exe",
        "AuraPrismTaskbarLyric.exe",
        "AuraPrismCapsulePlayer.exe",
        "AuraPrismRecap.exe",
        "ThefenMediaPlayer.exe",
        "ThefenSettings.exe",
        "ThefenDesktopLyric.exe",
        "ThefenTaskbarLyric.exe",
        "ThefenCapsulePlayer.exe",
        "ThefenCapsule.exe",
        "ThefenRecap.exe",
        "ThefenSummary.exe",
        "Uninstall.exe",
        "ThefenUninstall.exe"
    ]

    # 快速原生 taskkill 终止所有主程序与子进程树

    for p in all_proc_names:
        subprocess.run(["taskkill", "/F", "/T", "/IM", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)

    # 终止 SMTC 轮询 worker

    try:
        subprocess.run(["taskkill", "/F", "/FI", "WINDOWTITLE eq *smtc_bridge_worker*", "/IM", "powershell.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    except Exception:
        pass

    time.sleep(0.3)

def clean_legacy_thefen_install(target_install_dir: str):
    """彻底清理并覆盖旧版 Thefen Media Player，杜绝电脑上出现旧版残留"""
    import shutil
    legacy_dirs = set()
    local_app_data = os.environ.get("LOCALAPPDATA", "C:\\")
    default_thefen_dir = os.path.join(local_app_data, "Programs", "ThefenMediaPlayer")

    if os.path.isdir(default_thefen_dir):
        legacy_dirs.add(os.path.normpath(default_thefen_dir))

    for root_k in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root_k, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\ThefenMediaPlayer", 0, winreg.KEY_READ) as k:
                loc, _ = winreg.QueryValueEx(k, "InstallLocation")

                if loc and os.path.isdir(loc):
                    legacy_dirs.add(os.path.normpath(loc))
        except Exception:
            pass

    norm_target = os.path.normpath(target_install_dir).lower()

    # 迁移 LocalAppData 下的 player_config.json 与历史足迹
    try:
        old_appdata_dir = os.path.join(local_app_data, "ThefenMediaPlayer")
        new_appdata_dir = os.path.join(local_app_data, "AuraPrism")
        os.makedirs(new_appdata_dir, exist_ok=True)
        old_appdata_cfg = os.path.join(old_appdata_dir, "player_config.json")
        new_appdata_cfg = os.path.join(new_appdata_dir, "player_config.json")
        if os.path.isfile(old_appdata_cfg):
            if not os.path.isfile(new_appdata_cfg):
                shutil.copy2(old_appdata_cfg, new_appdata_cfg)
            else:
                try:
                    with open(old_appdata_cfg, "r", encoding="utf-8") as of:
                        ocfg = json.load(of)
                    with open(new_appdata_cfg, "r", encoding="utf-8") as nf:
                        ncfg = json.load(nf)
                    os_set = ocfg.get("settings", ocfg)
                    ns_set = ncfg.get("settings", ncfg)
                    for k in ("capsuleEnabled", "dtEnabled", "tbEnabled", "capsulePosX", "capsulePosY", "capsuleWidth", "capsuleCoverSize", "saveFolderPath"):
                        if k in os_set and k not in ns_set:
                            ns_set[k] = os_set[k]
                    with open(new_appdata_cfg, "w", encoding="utf-8") as wf:
                        json.dump(ncfg, wf, ensure_ascii=False, indent=2)
                except Exception:
                    pass
            try:
                os.remove(old_appdata_cfg)
            except Exception:
                pass
        # 迁移历史足迹
        old_appdata_hist = os.path.join(old_appdata_dir, "history")
        new_appdata_hist = os.path.join(new_appdata_dir, "history")
        if os.path.isdir(old_appdata_hist):
            os.makedirs(new_appdata_hist, exist_ok=True)
            for fn in os.listdir(old_appdata_hist):
                src_f = os.path.join(old_appdata_hist, fn)
                dst_f = os.path.join(new_appdata_hist, fn)
                if not os.path.exists(dst_f):
                    shutil.copy2(src_f, dst_f)
    except Exception:
        pass

    # 如果存在旧安装目录且与目标目录不同，将配置、足迹和预设迁移到新目标目录，然后彻底删除旧目录

    for old_dir in legacy_dirs:
        if old_dir.lower() != norm_target:
            try:
                # 迁移配置文件

                old_cfg = os.path.join(old_dir, "thefen_config.json")
                new_cfg = os.path.join(target_install_dir, "thefen_config.json")

                if os.path.isfile(old_cfg) and not os.path.exists(new_cfg):
                    os.makedirs(target_install_dir, exist_ok=True)
                    shutil.copy2(old_cfg, new_cfg)

                # 迁移历史听歌足迹

                old_hist = os.path.join(old_dir, "history")
                new_hist = os.path.join(target_install_dir, "history")

                if os.path.isdir(old_hist):
                    os.makedirs(new_hist, exist_ok=True)

                    for fn in os.listdir(old_hist):
                        if fn.lower().startswith("history_") and fn.lower().endswith(".json"):
                            src_f = os.path.join(old_hist, fn)
                            dst_f = os.path.join(new_hist, fn)

                            if not os.path.exists(dst_f):
                                shutil.copy2(src_f, dst_f)

                # 迁移用户自定义预设

                old_presets = os.path.join(old_dir, "thefen_presets")
                new_presets = os.path.join(target_install_dir, "thefen_presets")

                if os.path.isdir(old_presets):
                    os.makedirs(new_presets, exist_ok=True)

                    for fn in os.listdir(old_presets):
                        src_f = os.path.join(old_presets, fn)
                        dst_f = os.path.join(new_presets, fn)

                        if not os.path.exists(dst_f):
                            if os.path.isdir(src_f):
                                shutil.copytree(src_f, dst_f)
                            else:
                                shutil.copy2(src_f, dst_f)

                # 迁移完成后彻底移除旧目录

                shutil.rmtree(old_dir, ignore_errors=True)
            except Exception:
                pass

    # 彻底删除桌面与开始菜单的所有旧版 Thefen 与 Aura Prism 快捷方式

    shortcut_dirs = [
        # 仅清理开始菜单中的旧快捷方式，绝不删除用户桌面已存在的快捷方式（避免重置桌面图标位置）
        os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
        os.path.join(os.environ.get("ALLUSERSPROFILE", "C:\\ProgramData"), "Microsoft", "Windows", "Start Menu", "Programs"),
    ]
    shortcut_names = [
        "Thefen Media Player.lnk", "ThefenMediaPlayer.lnk",
        "Thefen Media Player - 快捷方式.lnk", "ThefenMediaPlayer - 快捷方式.lnk",
        "Aura Prism.lnk", "AuraPrism.lnk"
    ]

    for d in shortcut_dirs:
        for n in shortcut_names:
            fp = os.path.join(d, n)

            if os.path.exists(fp):
                try: os.remove(fp)
                except Exception: pass

    # 删除开始菜单中的旧文件夹

    start_folders_to_delete = [
        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Thefen Media Player"),
        os.path.join(os.environ.get("ALLUSERSPROFILE", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs\Thefen Media Player")
    ]

    for f_dir in start_folders_to_delete:
        if os.path.isdir(f_dir):
            try: shutil.rmtree(f_dir, ignore_errors=True)
            except Exception: pass

    # 彻底删除控制面板旧卸载注册表项

    for root_k in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            winreg.DeleteKey(root_k, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\ThefenMediaPlayer")
        except Exception:
            pass

    # 清理开机启动项注册表中的旧条目

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
            try: winreg.DeleteValue(k, "ThefenMediaPlayer")
            except Exception: pass

            try: winreg.DeleteValue(k, "Thefen Media Player")
            except Exception: pass
    except Exception:
        pass

def register_uninstaller(install_dir: str):
    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\AuraPrism"

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
            display_ico = os.path.join(install_dir, "thefen_assets", "app.ico")

            if not os.path.exists(display_ico):
                display_ico = os.path.join(install_dir, "AuraPrism.exe")

            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
            winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
            winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, install_dir)
            winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, display_ico)
            winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, f'"{os.path.join(install_dir, "Uninstall.exe")}"')
            winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)

            # 关联 .thefentheme 主题文件与 .ap 配置文件
            try:
                target_exe = os.path.join(install_dir, "AuraPrism.exe")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.thefentheme") as k_ext:
                    winreg.SetValueEx(k_ext, "", 0, winreg.REG_SZ, "AuraPrism.Theme")
                prog_key = r"Software\Classes\AuraPrism.Theme"
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_key) as k_prog:
                    winreg.SetValueEx(k_prog, "", 0, winreg.REG_SZ, "Aura Prism 主题配置文件")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_key + r"\DefaultIcon") as k_ico:
                    winreg.SetValueEx(k_ico, "", 0, winreg.REG_SZ, f'"{target_exe}",0')
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_key + r"\shell\open\command") as k_cmd:
                    winreg.SetValueEx(k_cmd, "", 0, winreg.REG_SZ, f'"{target_exe}" "%1"')

                # 关联 .ap 预设方案文件
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.ap") as k_ap:
                    winreg.SetValueEx(k_ap, "", 0, winreg.REG_SZ, "AuraPrism.ap")
                prog_ap = r"Software\Classes\AuraPrism.ap"
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_ap) as k_prog_ap:
                    winreg.SetValueEx(k_prog_ap, "", 0, winreg.REG_SZ, "Aura Prism 播放器配置方案")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_ap + r"\DefaultIcon") as k_ico:
                    winreg.SetValueEx(k_ico, "", 0, winreg.REG_SZ, f'"{target_exe}",0')
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_ap + r"\shell\open\command") as k_cmd:
                    winreg.SetValueEx(k_cmd, "", 0, winreg.REG_SZ, f'"{target_exe}" "%1"')

                # 写入 Explorer FileExts 确保双击直接调用
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.ap\OpenWithProgids") as k_owp:
                    winreg.SetValueEx(k_owp, "AuraPrism.ap", 0, winreg.REG_NONE, b"")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.ap\OpenWithList") as k_owl:
                    winreg.SetValueEx(k_owl, "a", 0, winreg.REG_SZ, "AuraPrism.exe")
                    winreg.SetValueEx(k_owl, "MRUList", 0, winreg.REG_SZ, "a")

                # Applications
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\AuraPrism.exe\shell\open\command") as k_app_cmd:
                    winreg.SetValueEx(k_app_cmd, "", 0, winreg.REG_SZ, f'"{target_exe}" "%1"')
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\AuraPrism.exe\SupportedTypes") as k_app_types:
                    winreg.SetValueEx(k_app_types, ".ap", 0, winreg.REG_SZ, "")
                    winreg.SetValueEx(k_app_types, ".thefentheme", 0, winreg.REG_SZ, "")

                # App Paths
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths\AuraPrism.exe") as k_path:
                    winreg.SetValueEx(k_path, "", 0, winreg.REG_SZ, target_exe)
                    winreg.SetValueEx(k_path, "Path", 0, winreg.REG_SZ, install_dir)

                # 通知系统刷新文件关联
                try:
                    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
                except Exception:
                    pass
            except Exception:
                pass
    except Exception:
        pass
    try:
        with open(os.path.join(install_dir, "version.txt"), "w", encoding="utf-8") as f:
            f.write(APP_VERSION)
    except Exception:
        pass

class InstallerAPI:
    def __init__(self):
        self._win = None
        self.install_dir = DEFAULT_INSTALL_DIR
        self._is_installing = False
        self._is_cancelled = False

    def bind_window(self, win):
        self._win = win

    def get_default_dir(self) -> str:
        return self.install_dir

    def choose_dir(self) -> str:
        if self._is_installing:
            return self.install_dir

        try:
            res = self._win.create_file_dialog(webview.FOLDER_DIALOG, directory=os.path.dirname(self.install_dir))

            if res and len(res) > 0:
                chosen = os.path.normpath(res[0])

                if not chosen.lower().endswith("auraprism"):
                    chosen = os.path.join(chosen, "AuraPrism")

                self.install_dir = chosen
                return chosen
        except Exception:
            pass

        return self.install_dir

    def start_install(self, target_dir: str, add_desktop_lnk: bool, auto_launch: bool):
        self.install_dir = os.path.normpath((target_dir or DEFAULT_INSTALL_DIR).strip())
        self._is_installing = True
        self._is_cancelled = False

        def _worker():
            try:
                installed_ver = get_installed_version(self.install_dir)
                main_alive = bool(user32.FindWindowW(None, "Aura Prism") or user32.FindWindowW(None, "Thefen Media Player"))
                live_dt_open = bool(user32.FindWindowW(None, "Thefen Desktop Lyric Host")) if main_alive else None
                live_tb_open = bool(user32.FindWindowW(None, "Thefen Taskbar Lyric Host")) if main_alive else None
                live_cap_open = bool(user32.FindWindowW(None, "Aura Prism Capsule Host") or user32.FindWindowW(None, "Thefen Capsule Host")) if main_alive else None
                self._win.evaluate_js("window.updateProgress(6, '正在彻底终止正在运行的旧版本与后台进程树...')")
                ensure_all_processes_terminated_sync(self.install_dir)
                self._win.evaluate_js("window.updateProgress(12, '正在迁移历史数据并彻底清理旧版残留...')")
                clean_legacy_thefen_install(self.install_dir)

                # 再次确认确保目录可写

                os.makedirs(self.install_dir, exist_ok=True)
                presets_dir = os.path.join(self.install_dir, "thefen_presets")
                def_presets_dir = os.path.join(self.install_dir, "thefen_default_presets")
                assets_dir = os.path.join(self.install_dir, "thefen_assets")
                avatar_dir = os.path.join(assets_dir, "avatar")
                qrcodes_dir = os.path.join(assets_dir, "qrcodes")
                os.makedirs(presets_dir, exist_ok=True)
                os.makedirs(def_presets_dir, exist_ok=True)
                os.makedirs(assets_dir, exist_ok=True)
                # 覆盖安装时清空旧版残留的头像与二维码图片，保证与安装包内正式资源 1:1 一致
                for _clean_d in (avatar_dir, qrcodes_dir):
                    if os.path.isdir(_clean_d):
                        try:
                            shutil.rmtree(_clean_d, ignore_errors=True)
                        except Exception:
                            pass
                os.makedirs(avatar_dir, exist_ok=True)
                os.makedirs(qrcodes_dir, exist_ok=True)

                # 100% 保护用户现有配置与日结历史：安装前进行双重热备份

                import tempfile
                app_data_dir = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism")
                os.makedirs(app_data_dir, exist_ok=True)
                cfg_backup_file = os.path.join(tempfile.gettempdir(), f"auraprism_cfg_bak_{os.getpid()}.json")
                live_cfg_file = os.path.join(app_data_dir, "player_config.json")

                if os.path.isfile(live_cfg_file):
                    try:
                        if main_alive:
                            with open(live_cfg_file, "r", encoding="utf-8") as _rf:
                                _c_obj = json.load(_rf)
                            _s_obj = _c_obj.get("settings", _c_obj)
                            if isinstance(_s_obj, dict):
                                _s_obj["dtEnabled"] = bool(live_dt_open)
                                _s_obj["tbEnabled"] = bool(live_tb_open)
                                _s_obj["capsuleEnabled"] = bool(live_cap_open)
                                with open(live_cfg_file, "w", encoding="utf-8") as _wf:
                                    json.dump(_c_obj, _wf, ensure_ascii=False, indent=2)
                        shutil.copy2(live_cfg_file, cfg_backup_file)
                        log_debug(f"Backed up user config to {cfg_backup_file}")
                    except Exception as e:
                        log_debug(f"Config backup err: {e}")

                hist_backup_dir = os.path.join(tempfile.gettempdir(), f"thefen_install_hist_bak_{int(time.time())}")
                app_data_hist_dir = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism", "history")
                inst_hist_dir = os.path.join(self.install_dir, "history")

                for d in (app_data_hist_dir, inst_hist_dir):
                    if os.path.isdir(d):
                        try:
                            os.makedirs(hist_backup_dir, exist_ok=True)

                            for fn in os.listdir(d):
                                if fn.lower().startswith("history_") and fn.lower().endswith(".json"):
                                    src = os.path.join(d, fn)
                                    dst = os.path.join(hist_backup_dir, fn)

                                    if os.path.isfile(src) and not os.path.exists(dst):
                                        shutil.copy2(src, dst)
                        except Exception:
                            pass

                payload_zip = get_resource_path("app_payload.zip")

                if os.path.exists(payload_zip):
                    with zipfile.ZipFile(payload_zip, "r") as zf:
                        members = zf.namelist()
                        total = max(1, len(members))

                        for idx, m in enumerate(members):
                            if self._is_cancelled:
                                return

                            # 带容错重试的安全解压逻辑，彻底防止文件句柄延迟释放引发覆盖失败

                            for _retry_idx in range(6):
                                try:
                                    zf.extract(m, self.install_dir)
                                    break
                                except (PermissionError, OSError) as _ex:
                                    if _retry_idx < 5:
                                        ensure_all_processes_terminated_sync(self.install_dir)
                                        time.sleep(0.35)
                                    else:
                                        raise _ex

                            pct = 15 + int((idx + 1) / total * 65)
                            self._win.evaluate_js(f"window.updateProgress({pct}, '正在释放程序组件与预设资源 ({idx+1}/{total})...')")

                if os.path.isdir(def_presets_dir):
                    for fn in os.listdir(def_presets_dir):
                        if fn.lower().endswith(".json"):
                            src_p = os.path.join(def_presets_dir, fn)
                            dst_p = os.path.join(presets_dir, fn)

                            if os.path.isfile(src_p):
                                shutil.copy2(src_p, dst_p)

                # 首次安装：若用户的配置尚未生成，直接将通用默认设置写入 player_config.json

                app_data_cfg_dir = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism")
                os.makedirs(app_data_cfg_dir, exist_ok=True)
                app_data_cfg_file = os.path.join(app_data_cfg_dir, "player_config.json")

                if not os.path.isfile(app_data_cfg_file):
                    def_preset_src = os.path.join(def_presets_dir, "通用默认设置.json")
                    if os.path.isfile(def_preset_src):
                        try:
                            with open(def_preset_src, "r", encoding="utf-8") as _rf:
                                _init_c = json.load(_rf)
                            _init_s = _init_c.get("settings", _init_c)
                            if isinstance(_init_s, dict):
                                _init_s["dtEnabled"] = False
                                _init_s["tbEnabled"] = False
                                _init_s["capsuleEnabled"] = False
                            with open(app_data_cfg_file, "w", encoding="utf-8") as _wf:
                                json.dump(_init_c, _wf, ensure_ascii=False, indent=2)
                        except Exception:
                            pass

                # 安装后还原用户已有配置文件，严禁重置为默认设置

                if os.path.isfile(cfg_backup_file):
                    try:
                        shutil.copy2(cfg_backup_file, live_cfg_file)
                        log_debug(f"Restored user config from {cfg_backup_file}")
                    except Exception as e:
                        log_debug(f"Config restore err: {e}")

                # 安装后恢复并双向同步日结历史记录，确保能够100%识别到历史记录

                os.makedirs(app_data_hist_dir, exist_ok=True)
                os.makedirs(inst_hist_dir, exist_ok=True)

                if os.path.isdir(hist_backup_dir):
                    try:
                        for fn in os.listdir(hist_backup_dir):
                            if fn.lower().startswith("history_") and fn.lower().endswith(".json"):
                                src = os.path.join(hist_backup_dir, fn)

                                for target_d in (app_data_hist_dir, inst_hist_dir):
                                    dst = os.path.join(target_d, fn)

                                    if os.path.isfile(src) and not os.path.exists(dst):
                                        shutil.copy2(src, dst)
                    except Exception:
                        pass

                self._win.evaluate_js("window.updateProgress(88, '正在写入注册表与创建快捷方式...')")
                thefen_exe = os.path.join(self.install_dir, "ThefenMediaPlayer.exe")
                aura_exe = os.path.join(self.install_dir, "AuraPrism.exe")

                if os.path.isfile(thefen_exe) and not os.path.isfile(aura_exe):
                    try:
                        shutil.copy2(thefen_exe, aura_exe)
                    except Exception:
                        pass

                main_exe = aura_exe if os.path.isfile(aura_exe) else thefen_exe

                # 清理安装目录中遗留的旧版 Thefen*.exe，确保电脑中只有纯正的 Aura Prism

                for old_bin in (
                    "ThefenMediaPlayer.exe", "ThefenSettings.exe", "ThefenDesktopLyric.exe",
                    "ThefenTaskbarLyric.exe", "ThefenCapsulePlayer.exe", "ThefenCapsule.exe",
                    "ThefenRecap.exe", "ThefenSummary.exe", "ThefenMediaPlayer_Setup.exe"
                ):
                    ob_p = os.path.join(self.install_dir, old_bin)

                    if os.path.exists(ob_p):
                        try: os.remove(ob_p)
                        except Exception: pass

                register_uninstaller(self.install_dir)
                start_menu_dir = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs")

                if os.path.isdir(start_menu_dir):
                    create_shortcut(main_exe, os.path.join(start_menu_dir, "Aura Prism.lnk"))

                if add_desktop_lnk:
                    # 检测桌面是否已经放了快捷方式（避免覆盖重置图标在桌面上的摆放位置）
                    desk_dirs = [
                        os.path.join(os.path.expanduser("~"), "Desktop"),
                        os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop"),
                        os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"),
                        os.path.join(os.environ.get("PUBLIC", ""), "Desktop")
                    ]
                    existing_shortcut_path = None
                    for d_dir in desk_dirs:
                        if not d_dir or not os.path.isdir(d_dir):
                            continue
                        for cand_name in ["Aura Prism.lnk", "AuraPrism.lnk", "Thefen Media Player.lnk", "ThefenMediaPlayer.lnk"]:
                            cand_path = os.path.join(d_dir, cand_name)
                            if os.path.exists(cand_path):
                                existing_shortcut_path = cand_path
                                break
                        if existing_shortcut_path:
                            break

                    if existing_shortcut_path:
                        # 桌面已有快捷方式：仅就地更新 TargetPath，绝不删除重置其在桌面上的排版与坐标
                        try:
                            create_shortcut(main_exe, existing_shortcut_path)
                        except Exception:
                            pass
                    else:
                        # 桌面完全没有快捷方式时才新建
                        target_desk = os.path.join(os.path.expanduser("~"), "Desktop")
                        if not os.path.isdir(target_desk):
                            target_desk = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop")
                        if os.path.isdir(target_desk):
                            create_shortcut(main_exe, os.path.join(target_desk, "Aura Prism.lnk"))

                try:
                    _ensure_webview2_runtime(
                        lambda p, m: self._win.evaluate_js(
                            f"try{{if(window.updateProgress)window.updateProgress({int(p)},{json.dumps(str(m), ensure_ascii=False)});}}catch(e){{}}"
                        )
                    )
                except Exception:
                    pass

                self._win.evaluate_js("try{if(window.updateProgress)window.updateProgress(100, '安装完成，正在启动并自动关闭向导...');}catch(e){}")
                time.sleep(0.4)

                if auto_launch and os.path.exists(main_exe):
                    subprocess.Popen([main_exe], cwd=self.install_dir, creationflags=0x08000000)

                time.sleep(0.2)
                os._exit(0)
            except Exception as e:
                err_msg = json.dumps(f"安装失败: {str(e)}", ensure_ascii=False)
                self._win.evaluate_js(f"try{{if(window.updateProgress)window.updateProgress(0, {err_msg});}}catch(e){{}}")

        threading.Thread(target=_worker, daemon=True).start()
        return True

    def close_installer(self):
        if self._is_installing:
            self._is_cancelled = True

            try:
                if self.install_dir and os.path.exists(self.install_dir):
                    for fn in ("AuraPrism.exe", "ThefenSettings.exe", "ThefenDesktopLyric.exe", "ThefenTaskbarLyric.exe", "Uninstall.exe"):
                        fp = os.path.join(self.install_dir, fn)

                        if os.path.exists(fp):
                            try: os.remove(fp)
                            except Exception: pass
            except Exception:
                pass

        if self._win:
            try: self._win.destroy()
            except Exception: pass

        os._exit(0)

    def minimize_window(self):
        try:
            if self._win:
                self._win.minimize()
            else:
                hwnd = user32.FindWindowW(None, "安装 Aura Prism 1.0")
                if hwnd:
                    user32.ShowWindow(hwnd, 6)
        except Exception:
            pass
        return True

    def close_window(self):
        return self.close_installer()

    def _get_hwnd(self):
        if getattr(self, "_hwnd", None) and user32.IsWindow(self._hwnd):
            return self._hwnd
        if self._win and hasattr(self._win, "native") and self._win.native:
            try:
                h = self._win.native.Handle
                if isinstance(h, int):
                    self._hwnd = h
                elif hasattr(h, "ToInt64"):
                    self._hwnd = int(h.ToInt64())
                elif hasattr(h, "ToInt32"):
                    self._hwnd = int(h.ToInt32())
                if self._hwnd and user32.IsWindow(self._hwnd):
                    return self._hwnd
            except Exception:
                pass
        self._hwnd = user32.FindWindowW(None, "安装 Aura Prism 1.0") or user32.FindWindowW(None, "Aura Prism 1.0 安装向导")
        return self._hwnd

    def start_drag(self):
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return False
            def _do_drag():
                try:
                    native_form = getattr(self._win, "native", None) if self._win else None
                    def _os_move():
                        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                        win_tid = user32.GetWindowThreadProcessId(hwnd, None)
                        attached = False
                        if cur_tid != win_tid and win_tid:
                            attached = bool(user32.AttachThreadInput(cur_tid, win_tid, True))
                        try:
                            user32.ReleaseCapture()
                            user32.SendMessageW(hwnd, 0x0112, 0xF012, 0)
                        finally:
                            if attached:
                                user32.AttachThreadInput(cur_tid, win_tid, False)
                    if native_form is not None and getattr(native_form, "InvokeRequired", False):
                        try:
                            import System
                            native_form.Invoke(System.Action(_os_move))
                            return
                        except Exception:
                            pass
                    _os_move()
                except Exception:
                    pass
            threading.Thread(target=_do_drag, daemon=True).start()
        except Exception:
            pass
        return True

if __name__ == "__main__":
    log_debug(f"Python executable: {sys.executable}, frozen: {getattr(sys, 'frozen', False)}")

    if hasattr(sys, '_MEIPASS'):
        log_debug(f"_MEIPASS: {sys._MEIPASS}")

        try:
            log_debug(f"Files in _MEIPASS: {os.listdir(sys._MEIPASS)[:30]}")
        except Exception as e:
            log_debug(f"Failed to list _MEIPASS: {e}")

    api = InstallerAPI()
    is_light, accent_hex = get_installer_theme_and_accent()
    theme_val = "light" if is_light else "dark"
    html_path = get_resource_path("installer.html")
    log_debug(f"Resolved html_path: {html_path}, exists: {os.path.isfile(html_path)}")

    if not os.path.isfile(html_path):
        html_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "installer.html")
        log_debug(f"Fallback html_path: {html_path}, exists: {os.path.isfile(html_path)}")

    log_debug("Creating webview window...")
    html_content = None
    try:
        with open(html_path, "r", encoding="utf-8") as hf:
            html_content = hf.read()
        html_content = html_content.replace('<html lang="zh-CN" data-theme="dark">', f'<html lang="zh-CN" data-theme="{theme_val}">')
        runtime_override = f"""<style id="runtime-accent-override">
:root, [data-theme='light'] {{ --primary: {accent_hex} !important; }}
.btn.primary {{ background: {accent_hex} !important; border-color: {accent_hex} !important; }}
.prog-fill {{ background: {accent_hex} !important; }}
.winui-checkbox input:checked + .winui-checkbox-box,
.winui-checkbox.is-checked .winui-checkbox-box {{ background: {accent_hex} !important; border-color: {accent_hex} !important; }}
input[type="text"]:focus,
[data-theme="light"] input[type="text"]:focus {{ border-color: {accent_hex} !important; border-bottom-color: {accent_hex} !important; }}
</style></head>"""
        html_content = html_content.replace("</head>", runtime_override, 1)
    except Exception as he:
        log_debug(f"Failed to load inline installer html: {he}")
        html_content = None

    win_kwargs = dict(
        title="安装 Aura Prism 1.0",
        js_api=api,
        width=580,
        height=405,
        resizable=False,
        frameless=True,
        easy_drag=False,
        background_color="#f4f4f7" if is_light else "#141419",
    )
    if html_content:
        win_kwargs["html"] = html_content
    else:
        win_kwargs["url"] = html_path + f"?theme={theme_val}&accent={accent_hex.lstrip('#')}"

    win = webview.create_window(**win_kwargs)
    api.bind_window(win)

    def on_loaded():
        log_debug("win.events.loaded fired!")

        try:
            theme_val_local = "light" if is_light else "dark"
            inject_js = (
                f'try {{ if (window.__applyInstallerTheme) window.__applyInstallerTheme("{theme_val_local}", "{accent_hex}"); }} catch (e) {{}}'
            )
            win.evaluate_js(inject_js)
            hwnd = api._get_hwnd() or user32.FindWindowW(None, "安装 Aura Prism 1.0")

            if hwnd and dwmapi:
                dwmapi.DwmSetWindowAttribute(
                    hwnd, 20, ctypes.byref(ctypes.c_int(0 if is_light else 1)), 4
                )
        except Exception:
            pass

    win.events.loaded += on_loaded
    log_debug("Calling webview.start()...")
    webview.start(debug=False)
    log_debug("webview.start() returned.")
