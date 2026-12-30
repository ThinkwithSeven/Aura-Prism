import ctypes
from ctypes import wintypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import winreg
import webview

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
ERROR_ALREADY_EXISTS = 183
_UNINSTALL_MUTEX = kernel32.CreateMutexW(None, False, "Global\\AuraPrism_Uninstall_Mutex_v10")

if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
    def _find_uninstaller_hwnd() -> int:
        h = user32.FindWindowW(None, "卸载 Aura Prism 1.0")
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
                    if "卸载 Aura Prism" in buf.value:
                        found_h = hwnd
                        return False
            return True
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        return found_h

    for _ in range(40):
        target_hwnd = _find_uninstaller_hwnd()
        if target_hwnd:
            user32.ShowWindow(target_hwnd, 9)  # SW_RESTORE
            user32.ShowWindow(target_hwnd, 5)  # SW_SHOW
            user32.SetForegroundWindow(target_hwnd)
            break
        time.sleep(0.1)
    os._exit(0)
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

except Exception:

    pass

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

def get_exe_dir() -> str:

    if getattr(sys, "frozen", False):

        return os.path.dirname(sys.executable)

    return os.path.dirname(os.path.abspath(__file__))

INSTALL_DIR = get_exe_dir()

APP_DATA_DIR = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism")

class UninstallerAPI:

    def __init__(self):

        self._win = None

    def bind_window(self, win):

        self._win = win

    def start_uninstall(self, remove_user_data: bool):

        self._is_uninstalling = True

        def _worker():

            try:

                self._win.evaluate_js("window.updateStatus('正在关闭正在运行的程序进程...')")

                # 彻底终止所有相关进程树（包括各模块及 Edge WebView2 子进程）

                procs_to_terminate = (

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

                    "ThefenSummary.exe"

                )

                for proc_name in procs_to_terminate:

                    subprocess.run(["taskkill", "/F", "/T", "/IM", proc_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)

                if self.install_dir and os.path.isdir(self.install_dir):

                    try:

                        norm_dir = os.path.normpath(self.install_dir).replace("'", "''")

                        ps_script = (

                            f"$dir = '{norm_dir}'; "

                            r"Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($dir, [System.StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

                        )

                        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)

                    except Exception:

                        pass

                time.sleep(0.6)

                self._win.evaluate_js("window.updateStatus('正在清理快捷方式与注册表信息...')")

                for lnk in (

                    os.path.join(os.path.expanduser("~"), "Desktop", "Aura Prism.lnk"),

                    os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Aura Prism.lnk"),

                ):

                    if os.path.exists(lnk):

                        try:

                            os.remove(lnk)

                        except Exception:

                            pass

                try:

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\AuraPrism")

                except Exception:

                    pass

                try:

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.ap")

                except Exception:

                    pass

                try:

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.thefentheme")

                except Exception:

                    pass

                try:

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Config\shell\open\command")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Config\shell\open")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Config\shell")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Config\DefaultIcon")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Config")

                except Exception:

                    pass

                try:

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Theme\shell\open\command")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Theme\shell\open")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Theme\shell")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Theme\DefaultIcon")

                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AuraPrism.Theme")

                except Exception:

                    pass

                if remove_user_data and os.path.isdir(APP_DATA_DIR):

                    # 保护日结记录：即便清理本地配置与缓存，也绝对保留用户的珍贵听歌足迹记录

                    history_dir = os.path.join(APP_DATA_DIR, "history")

                    temp_hist_backup = None

                    if os.path.isdir(history_dir) and os.listdir(history_dir):

                        try:

                            import tempfile

                            temp_hist_backup = os.path.join(tempfile.gettempdir(), f"thefen_hist_backup_{int(time.time())}")

                            shutil.copytree(history_dir, temp_hist_backup, dirs_exist_ok=True)

                        except Exception:

                            pass

                    try:

                        for item in os.listdir(APP_DATA_DIR):

                            if item.lower() == "history":

                                continue

                            p = os.path.join(APP_DATA_DIR, item)

                            if os.path.isdir(p):

                                shutil.rmtree(p, ignore_errors=True)

                            elif os.path.isfile(p):

                                try: os.remove(p)

                                except Exception: pass

                    except Exception:

                        pass

                    if temp_hist_backup and os.path.isdir(temp_hist_backup):

                        try:

                            os.makedirs(history_dir, exist_ok=True)

                            for fn in os.listdir(temp_hist_backup):

                                src = os.path.join(temp_hist_backup, fn)

                                dst = os.path.join(history_dir, fn)

                                if os.path.isfile(src) and not os.path.exists(dst):

                                    shutil.copy2(src, dst)

                        except Exception:

                            pass

                self._win.evaluate_js("window.onUninstallDone()")

            except Exception as e:

                self._win.evaluate_js(f"window.updateStatus('卸载异常: {e}')")

        threading.Thread(target=_worker, daemon=True).start()

        return True

    def finish_and_self_delete(self):

        cmd = f'cmd.exe /C timeout /t 2 /nobreak >nul & rmdir /s /q "{INSTALL_DIR}"'

        subprocess.Popen(cmd, shell=True, creationflags=0x08000000)

        os._exit(0)

    def cancel_close(self):
        if getattr(self, "_is_uninstalling", False):
            return
        if self._win:
            try: self._win.destroy()
            except Exception: pass
        os._exit(0)

    def minimize_window(self):
        try:
            if self._win:
                self._win.minimize()
            else:
                hwnd = user32.FindWindowW(None, "卸载 Aura Prism 1.0")
                if hwnd:
                    user32.ShowWindow(hwnd, 6)
        except Exception:
            pass
        return True

    def close_window(self):
        return self.cancel_close()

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
        self._hwnd = user32.FindWindowW(None, "卸载 Aura Prism 1.0")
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

UNINSTALL_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"/>
<meta http-equiv="X-UA-Compatible" content="IE=edge"/>
<title>卸载 Aura Prism 1.0</title>
<style>

  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; -ms-user-select: none; -webkit-font-smoothing: antialiased; }

  html, body {
    width: 100%;
    height: 100%;
    overflow: hidden;
  }

  :root {
    --bg-base: #141419;
    --text-primary: #ffffff;
    --text-sub: rgba(255, 255, 255, 0.68);
    --card-bg: rgba(255, 255, 255, 0.045);
    --card-border: rgba(255, 255, 255, 0.08);
    --btn-bg: rgba(255, 255, 255, 0.08);
    --btn-border: rgba(255, 255, 255, 0.14);
    --btn-hover: rgba(255, 255, 255, 0.15);
    --chk-bg: rgba(255, 255, 255, 0.05);
    --chk-border: rgba(255, 255, 255, 0.45);
    --chk-bg-hover: rgba(255, 255, 255, 0.10);
    --chk-border-hover: rgba(255, 255, 255, 0.70);
  }

  [data-theme="light"] {
    --bg-base: #f4f4f7;
    --text-primary: #141418;
    --text-sub: rgba(20, 20, 24, 0.68);
    --card-bg: #ffffff;
    --card-border: rgba(0, 0, 0, 0.09);
    --btn-bg: rgba(0, 0, 0, 0.05);
    --btn-border: rgba(0, 0, 0, 0.12);
    --btn-hover: rgba(0, 0, 0, 0.09);
    --chk-bg: #ffffff;
    --chk-border: rgba(0, 0, 0, 0.40);
    --chk-bg-hover: rgba(0, 0, 0, 0.04);
    --chk-border-hover: rgba(0, 0, 0, 0.65);
  }

  body {
    width: 100%; height: 100%; overflow: hidden;
    background: #141419;
    background: var(--bg-base);
    color: #ffffff;
    color: var(--text-primary);
    font-family: "Segoe UI Variable Display", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    display: flex; flex-direction: column; justify-content: space-between; padding: 0;
  }

  [data-theme="light"] body {
    background: #f4f4f7;
    background: var(--bg-base);
    color: #141418;
    color: var(--text-primary);
  }

  /* ================= 现代 Fluent 无边框自定义标题栏 ================= */
  .window-titlebar {
    height: 52px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 9px 0 16px;
    box-sizing: border-box;
    cursor: default;
    user-select: none;
    -ms-user-select: none;
    flex-shrink: 0;
  }

  .uninstaller-content,
  .uninstaller-content * {
    -webkit-app-region: no-drag !important;
  }

  /* ================= 亚克力高精度自定义提示气泡 (Custom Tooltip) ================= */
  #app-tooltip {
    position: fixed;
    z-index: 99999999;
    pointer-events: none;
    background: rgba(32, 32, 38, 0.94);
    backdrop-filter: blur(28px) saturate(180%);
    -webkit-backdrop-filter: blur(28px) saturate(180%);
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 7px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 500;
    color: #ffffff;
    white-space: nowrap;
    opacity: 0;
    visibility: hidden;
    transform: translate3d(0, 4px, 0) scale(0.94);
    transition: opacity 0.16s ease, transform 0.18s cubic-bezier(0.16, 1, 0.3, 1), visibility 0.16s ease;
    line-height: 1.35;
  }

  [data-theme="light"] #app-tooltip {
    background: rgba(255, 255, 255, 0.95) !important;
    color: #1a1a1f !important;
    border: 1px solid rgba(0, 0, 0, 0.12) !important;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.16) !important;
  }

  #app-tooltip.show {
    opacity: 1;
    visibility: visible;
    transform: translate3d(0, 0, 0) scale(1);
  }

  .window-titlebar-drag {
    display: flex;
    align-items: center;
    flex: 1;
    height: 100%;
  }

  .window-titlebar-title {
    font-size: 12.5px;
    font-weight: 600;
    color: rgba(255, 255, 255, 0.68);
    color: var(--text-sub);
    letter-spacing: 0.2px;
  }
  [data-theme="light"] .window-titlebar-title {
    color: rgba(20, 20, 24, 0.68);
    color: var(--text-sub);
  }

  .window-titlebar-controls {
    display: flex;
    align-items: center;
    height: 34px;
    -webkit-app-region: no-drag;
  }

  .window-titlebar-btn {
    position: relative;
    width: 34px;
    height: 34px;
    min-width: 34px;
    border-radius: 6px;
    border: none;
    margin: 0;
    padding: 0;
    background: transparent;
    color: rgba(255, 255, 255, 0.68);
    color: var(--text-sub);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    outline: none;
    box-sizing: border-box;
    -webkit-app-region: no-drag;
    user-select: none;
    -ms-user-select: none;
    transition: background-color 0.14s ease, color 0.14s ease;
  }

  .window-titlebar-btn + .window-titlebar-btn {
    margin-left: 3px;
  }

  [data-theme="light"] .window-titlebar-btn {
    color: rgba(20, 20, 24, 0.68);
    color: var(--text-sub);
  }

  /* 仅增大透明判定范围至窗口边缘与按钮之间，完全保持原生圆角 UI 视觉效果不变 */
  .window-titlebar-btn::before {
    content: "";
    position: absolute;
    top: -9px;
    bottom: -9px;
    left: -2px;
    right: -2px;
    z-index: 0;
    background: transparent !important;
    pointer-events: auto;
  }

  .window-titlebar-btn-close::before {
    right: -9px;
  }

  .window-titlebar-btn svg {
    position: relative;
    z-index: 1;
    pointer-events: none;
  }

  .window-titlebar-btn:hover {
    background: rgba(255, 255, 255, 0.15);
    background: var(--btn-hover);
    color: #ffffff;
    color: var(--text-primary);
  }

  [data-theme="light"] .window-titlebar-btn:hover {
    background: rgba(0, 0, 0, 0.09);
    background: var(--btn-hover);
    color: #141418;
    color: var(--text-primary);
  }

  .window-titlebar-btn:active {
    background: rgba(255, 255, 255, 0.16);
  }

  .window-titlebar-btn-close:hover {
    background: #c42b1c !important;
    color: #ffffff !important;
  }

  .window-titlebar-btn-close:active {
    background: #a82315 !important;
    color: #ffffff !important;
  }

  .uninstaller-content {
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
    padding: 8px 28px 24px 28px;
    box-sizing: border-box;
    min-height: 0;
  }

  .uninstaller-header {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    margin-bottom: 20px !important;
  }

  .title { font-size: 19px; font-weight: 700; color: #ffffff; color: var(--text-primary); line-height: 1.3; margin-bottom: 0 !important; }
  [data-theme="light"] .title { color: #141418; color: var(--text-primary); }

  .sub { font-size: 13px; color: rgba(255, 255, 255, 0.68); color: var(--text-sub); margin-top: 6px; line-height: 1.45; }
  [data-theme="light"] .sub { color: rgba(20, 20, 24, 0.68); color: var(--text-sub); }

  .uninstaller-header + .card {
    margin-top: 2px !important;
  }

  .card {
    background: rgba(255, 255, 255, 0.045);
    background: var(--card-bg);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-color: var(--card-border);
    border-radius: 10px;
    padding: 16px;
  }
  [data-theme="light"] .card {
    background: #ffffff;
    background: var(--card-bg);
    border: 1px solid rgba(0, 0, 0, 0.09);
    border-color: var(--card-border);
  }

  /* ================= WinUI 3 现代 Fluent CheckBox ================= */
  .winui-checkbox {
    display: inline-flex;
    align-items: center;
    font-size: 13px;
    color: #ffffff;
    color: var(--text-primary);
    cursor: pointer;
    user-select: none;
    -webkit-user-select: none;
    -ms-user-select: none;
    position: relative;
    line-height: 1.4;
  }
  [data-theme="light"] .winui-checkbox {
    color: #141418;
    color: var(--text-primary);
  }

  .winui-checkbox input[type="checkbox"] {
    position: absolute;
    left: -9999px;
    opacity: 0;
    width: 1px;
    height: 1px;
    margin: 0;
  }

  .winui-checkbox-box {
    width: 18px;
    height: 18px;
    margin-right: 10px;
    flex-shrink: 0;
    border-radius: 4px;
    border: 1px solid rgba(255, 255, 255, 0.45);
    border-color: var(--chk-border, rgba(255, 255, 255, 0.45));
    background: rgba(255, 255, 255, 0.05);
    background: var(--chk-bg, rgba(255, 255, 255, 0.05));
    display: inline-flex;
    align-items: center;
    justify-content: center;
    transition: all 0.14s cubic-bezier(0, 0, 0, 1);
    box-sizing: border-box;
  }
  [data-theme="light"] .winui-checkbox-box {
    border: 1px solid rgba(0, 0, 0, 0.40);
    border-color: var(--chk-border, rgba(0, 0, 0, 0.40));
    background: #ffffff;
    background: var(--chk-bg, #ffffff);
  }

  .winui-checkbox:hover .winui-checkbox-box {
    border-color: rgba(255, 255, 255, 0.68);
    border-color: var(--chk-border-hover, rgba(255, 255, 255, 0.68));
    background: rgba(255, 255, 255, 0.10);
    background: var(--chk-bg-hover, rgba(255, 255, 255, 0.10));
  }
  [data-theme="light"] .winui-checkbox:hover .winui-checkbox-box {
    border-color: rgba(0, 0, 0, 0.65);
    border-color: var(--chk-border-hover, rgba(0, 0, 0, 0.65));
    background: rgba(0, 0, 0, 0.04);
    background: var(--chk-bg-hover, rgba(0, 0, 0, 0.04));
  }

  .winui-checkbox:active .winui-checkbox-box {
    transform: scale(0.92);
  }

  .winui-checkbox input:checked + .winui-checkbox-box,
  .winui-checkbox.is-checked .winui-checkbox-box {
    background: #52b7e8 !important;
    background: var(--primary) !important;
    border-color: #52b7e8 !important;
    border-color: var(--primary) !important;
  }

  .winui-checkbox:hover input:checked + .winui-checkbox-box,
  .winui-checkbox.is-checked:hover .winui-checkbox-box {
    filter: brightness(1.08);
  }

  .winui-checkbox-glyph {
    width: 11px;
    height: 11px;
    display: block;
    stroke: #ffffff;
    stroke-width: 2.2;
    stroke-linecap: round;
    stroke-linejoin: round;
    fill: none;
    opacity: 0;
    visibility: hidden;
    transition: opacity 0.12s ease;
  }

  .winui-checkbox input:checked + .winui-checkbox-box .winui-checkbox-glyph,
  .winui-checkbox.is-checked .winui-checkbox-box .winui-checkbox-glyph {
    opacity: 1;
    visibility: visible;
  }

  .winui-checkbox.is-disabled,
  .winui-checkbox input:disabled ~ * {
    opacity: 0.45;
    cursor: not-allowed;
  }

  .footer { display: flex; align-items: center; justify-content: space-between; margin-top: auto; padding-top: 16px; }
  .footer-status { font-size: 12.5px; color: rgba(255, 255, 255, 0.68); color: var(--text-sub); }
  [data-theme="light"] .footer-status { color: rgba(20, 20, 24, 0.68); color: var(--text-sub); }
  .footer-btns { display: flex; align-items: center; }
  .footer-btns .btn + .btn { margin-left: 8px; }

  .btn {
    height: 34px; padding: 0 18px; border-radius: 7px;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-color: var(--btn-border);
    background: rgba(255, 255, 255, 0.08);
    background: var(--btn-bg);
    color: #ffffff;
    color: var(--text-primary);
    font-size: 13px; font-weight: 600; cursor: pointer; outline: none;
  }

  .btn:hover { background: rgba(255, 255, 255, 0.15); background: var(--btn-hover); }
  [data-theme="light"] .btn {
    border: 1px solid rgba(0, 0, 0, 0.12);
    border-color: var(--btn-border);
    background: rgba(0, 0, 0, 0.05);
    background: var(--btn-bg);
    color: #141418;
    color: var(--text-primary);
  }
  [data-theme="light"] .btn:hover {
    background: rgba(0, 0, 0, 0.09);
    background: var(--btn-hover);
  }

  .btn:disabled { opacity: 0.45; cursor: not-allowed; }

  .btn.danger { background: #e11d48; border-color: #e11d48; color: #ffffff !important; }

  .btn.primary { background: #52b7e8; background: var(--primary, #52b7e8); border-color: #52b7e8; border-color: var(--primary, #52b7e8); color: #ffffff !important; }

  input[type="checkbox"] { accent-color: var(--primary, #52b7e8); }

</style>

</head>

<body>
  <div class="window-titlebar" id="window-titlebar">
    <div class="window-titlebar-drag"></div>
    <div class="window-titlebar-controls no-drag">
      <button id="title-btn-min" class="window-titlebar-btn" type="button" data-tooltip="最小化" aria-label="最小化">
        <svg width="12" height="12" viewBox="0 0 12 12"><line x1="1" y1="6" x2="11" y2="6" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>
      </button>
      <button id="title-btn-close" class="window-titlebar-btn window-titlebar-btn-close" type="button" data-tooltip="关闭" aria-label="关闭">
        <svg width="12" height="12" viewBox="0 0 12 12"><line x1="2" y1="2" x2="10" y2="10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/><line x1="10" y1="2" x2="2" y2="10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>
      </button>
    </div>
  </div>

  <div class="uninstaller-content">
  <div class="uninstaller-header">
    <div class="title">卸载 Aura Prism 1.0</div>
    <div class="sub">确定要从您的电脑中移除 Aura Prism 1.0 及其全部组件吗？</div>
  </div>

  <div class="card">

    <label class="winui-checkbox" for="chk-clean">

      <input id="chk-clean" type="checkbox" />

      <span class="winui-checkbox-box">

        <svg class="winui-checkbox-glyph" width="11" height="11" viewBox="0 0 16 16">

          <path d="M3.5 8.2L6.8 11.5L12.5 4.8" stroke="#ffffff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>

        </svg>

      </span>

      <span>同时清除本地个性化配置与 WebView2 临时缓存（保留听歌日结记录）</span>

    </label>

  </div>

  <div class="footer">

    <div id="status-txt" class="footer-status"></div>

    <div class="footer-btns">

      <button id="btn-cancel" class="btn" type="button">取消</button>

      <button id="btn-uninstall" class="btn danger" type="button">确认卸载</button>

    </div>

  </div>
  </div>

  <script>
    (function() {
      var activeTooltipTarget = null;
      var tooltipShowTimer = null;

      function hasClass(el, cls) {
        if (!el) return false;
        var cn = " " + (el.className || "") + " ";
        return cn.indexOf(" " + cls + " ") !== -1;
      }

      function addClass(el, cls) {
        if (!el || hasClass(el, cls)) return;
        el.className = el.className ? (el.className + " " + cls) : cls;
      }

      function removeClass(el, cls) {
        if (!el || !el.className) return;
        var parts = el.className.split(/[ \t\r\n]+/);
        var out = [];
        for (var i = 0; i < parts.length; i++) {
          if (parts[i] && parts[i] !== cls) out.push(parts[i]);
        }
        el.className = out.join(" ");
      }

      function findAncestor(el, predicate) {
        var cur = el;
        while (cur && cur.nodeType === 1) {
          if (predicate(cur)) return cur;
          cur = cur.parentNode;
        }
        return null;
      }

      function isNoDragTarget(el) {
        return !!findAncestor(el, function(node) {
          if (hasClass(node, "no-drag")) return true;
          var tag = (node.tagName || "").toUpperCase();
          return tag === "BUTTON" || tag === "INPUT" || tag === "LABEL" || tag === "A";
        });
      }

      function syncCheckboxVisual(inputEl) {
        if (!inputEl) return;
        var label = findAncestor(inputEl, function(node) {
          return hasClass(node, "winui-checkbox");
        });
        if (!label) return;
        if (inputEl.checked) addClass(label, "is-checked");
        else removeClass(label, "is-checked");
        if (inputEl.disabled) addClass(label, "is-disabled");
        else removeClass(label, "is-disabled");
      }

      var chkClean = document.getElementById("chk-clean");
      if (chkClean) {
        syncCheckboxVisual(chkClean);
        chkClean.onchange = function() { syncCheckboxVisual(chkClean); };
        chkClean.onclick = function() { setTimeout(function() { syncCheckboxVisual(chkClean); }, 0); };
      }

      window.updateStatus = function(msg) {
        var el = document.getElementById("status-txt");
        if (el) el.innerText = msg || "";
      };

      window.onUninstallDone = function() {
        var st = document.getElementById("status-txt");
        if (st) st.innerText = "已完成卸载";
        var btn = document.getElementById("btn-uninstall");
        btn.innerText = "完成";
        btn.className = "btn primary";
        btn.disabled = false;
        btn.onclick = function() {
          if (window.pywebview && window.pywebview.api && window.pywebview.api.finish_and_self_delete) {
            window.pywebview.api.finish_and_self_delete();
          }
        };
      };

      document.getElementById("btn-cancel").onclick = function() {
        if (window.pywebview && window.pywebview.api && window.pywebview.api.cancel_close) {
          window.pywebview.api.cancel_close();
        }
      };

      document.getElementById("window-titlebar").onmousedown = function(e) {
        e = e || window.event;
        var btn = (typeof e.button === "number") ? e.button : 0;
        var tgt = e.target || e.srcElement;
        if (btn === 0 && !isNoDragTarget(tgt) && window.pywebview && window.pywebview.api && window.pywebview.api.start_drag) {
          window.pywebview.api.start_drag();
        }
      };

      function getAppTooltipEl() {
        var el = document.getElementById("app-tooltip");
        if (!el) {
          el = document.createElement("div");
          el.id = "app-tooltip";
          document.body.appendChild(el);
        }
        return el;
      }

      function showCustomTooltip(targetEl, text) {
        if (!text || !targetEl) return;
        var el = getAppTooltipEl();
        el.innerText = text;
        var r = targetEl.getBoundingClientRect();
        if (!r || (r.width === 0 && r.height === 0)) return;
        var tipW = el.offsetWidth || 60;
        var tipH = el.offsetHeight || 26;
        var x = r.left + (r.width - tipW) / 2;
        var y = r.bottom + 6;
        if (y + tipH > window.innerHeight - 6) {
          y = r.top - tipH - 6;
        }
        x = Math.max(6, Math.min(window.innerWidth - tipW - 6, x));
        el.style.left = Math.round(x) + "px";
        el.style.top = Math.round(y) + "px";
        addClass(el, "show");
      }

      function hideCustomTooltip() {
        clearTimeout(tooltipShowTimer);
        var el = document.getElementById("app-tooltip");
        if (el) removeClass(el, "show");
        activeTooltipTarget = null;
      }

      document.onmouseover = function(e) {
        e = e || window.event;
        var tgt = e.target || e.srcElement;
        var elWithTitle = findAncestor(tgt, function(n) { return n.hasAttribute && n.hasAttribute("title"); });
        if (elWithTitle) {
          var t = elWithTitle.getAttribute("title");
          if (t && t.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, "") && !elWithTitle.hasAttribute("data-tooltip")) {
            elWithTitle.setAttribute("data-tooltip", t.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, ""));
          }
          elWithTitle.removeAttribute("title");
        }
        var target = findAncestor(tgt, function(n) { return n.hasAttribute && n.hasAttribute("data-tooltip"); });
        if (!target) return;
        var txt = target.getAttribute("data-tooltip");
        if (!txt || !txt.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, "")) return;
        activeTooltipTarget = target;
        clearTimeout(tooltipShowTimer);
        tooltipShowTimer = setTimeout(function() {
          if (activeTooltipTarget === target) showCustomTooltip(target, txt);
        }, 100);
      };

      document.onmouseout = function(e) {
        e = e || window.event;
        var rel = e.relatedTarget || e.toElement;
        if (activeTooltipTarget && (!rel || !activeTooltipTarget.contains(rel))) {
          hideCustomTooltip();
        }
      };

      document.onmousedown = hideCustomTooltip;

      document.getElementById("title-btn-min").onclick = function() {
        if (window.pywebview && window.pywebview.api && window.pywebview.api.minimize_window) {
          window.pywebview.api.minimize_window();
        }
      };

      document.getElementById("title-btn-close").onclick = function() {
        if (window.pywebview && window.pywebview.api) {
          if (window.pywebview.api.close_window) window.pywebview.api.close_window();
          else if (window.pywebview.api.cancel_close) window.pywebview.api.cancel_close();
        }
      };

      document.getElementById("btn-uninstall").onclick = function() {
        if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.start_uninstall) return;
        var btnUninstall = document.getElementById("btn-uninstall");
        btnUninstall.disabled = true;
        document.getElementById("btn-cancel").disabled = true;
        document.getElementById("btn-cancel").style.display = "none";
        var chk = document.getElementById("chk-clean");
        chk.disabled = true;
        syncCheckboxVisual(chk);
        window.pywebview.api.start_uninstall(chk.checked);
      };
    })();
  </script>

  <div id="app-tooltip"></div>
</body>

</html>

"""

if __name__ == "__main__":

    api = UninstallerAPI()

    light_mode, accent_hex = get_installer_theme_and_accent()

    accent_override = f"""<style>
:root, [data-theme='light'] {{ --primary: {accent_hex} !important; }}
.btn.primary {{ background: {accent_hex} !important; border-color: {accent_hex} !important; }}
.winui-checkbox input:checked + .winui-checkbox-box,
.winui-checkbox.is-checked .winui-checkbox-box {{ background: {accent_hex} !important; border-color: {accent_hex} !important; }}
</style></head>"""

    html_content = UNINSTALL_HTML.replace('</head>', accent_override)

    html_content = html_content.replace('<html lang="zh-CN">', f'<html lang="zh-CN" data-theme="{"light" if light_mode else "dark"}">')

    win = webview.create_window(

        title="卸载 Aura Prism 1.0",

        html=html_content,

        js_api=api,

        width=500, height=318,
        resizable=False, frameless=True, easy_drag=False,

        background_color="#f4f4f7" if light_mode else "#141419"

    )

    api.bind_window(win)

    def on_loaded():

        hwnd = user32.FindWindowW(None, "卸载 Aura Prism 1.0")

        if hwnd:

            try:

                ctypes.windll.dwmapi.DwmSetWindowAttribute(

                    hwnd, 20, ctypes.byref(ctypes.c_int(0 if light_mode else 1)), 4

                )

            except Exception:

                pass

    win.events.loaded += on_loaded

    webview.start(debug=False)
