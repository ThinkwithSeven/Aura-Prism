import asyncio
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import winreg
try:
    import clr
    clr.AddReference('System')
    clr.AddReference('System.Windows.Forms')
    from System import Action
except Exception:
    Action = None

import webview

import bridge

# 启用 1ms 高精度多媒体时钟并禁用 Windows 11 EcoQoS (能效模式/降频限制)，确保窗口失去聚焦在后台时依然丝滑运行
try:
    ctypes.windll.winmm.timeBeginPeriod(1)
except Exception:
    pass

try:
    class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
        _fields_ = [("Version", wintypes.DWORD), ("ControlMask", wintypes.DWORD), ("StateMask", wintypes.DWORD)]
    _state = PROCESS_POWER_THROTTLING_STATE(1, 1, 0)
    ctypes.windll.kernel32.SetProcessInformation(
        ctypes.windll.kernel32.GetCurrentProcess(),
        4,  # ProcessPowerThrottling
        ctypes.byref(_state),
        ctypes.sizeof(_state)
    )
except Exception:
    pass

import os

import sys

import time

# 注册 FriendlyAppName，彻底去除 Windows 任务栏托盘折叠菜单中的 .exe 后缀

try:

    exe_name = os.path.basename(sys.executable if getattr(sys, "frozen", False) else "AuraPrism.exe")

    reg_app_key = rf"Software\Classes\Applications\{exe_name}"

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_app_key) as k:

        winreg.SetValueEx(k, "FriendlyAppName", 0, winreg.REG_SZ, "Aura Prism")

except Exception:

    pass

def setup_webview2_auto_permissions(window):

    """拦截并自动静默允许 WebView2 的所有权限请求（如字体访问、媒体控制等）"""

    def on_shown():

        try:

            # 兼容 pywebview WinForms 与 WPF 后端

            browser = getattr(window.gui, "browser", None)

            core = getattr(browser, "CoreWebView2", None)

            if core:

                def on_permission_requested(sender, args):

                    # 1 代表 COREWEBVIEW2_PERMISSION_STATE_ALLOW

                    args.State = 1

                    args.Handled = True

                core.PermissionRequested += on_permission_requested

        except Exception:

            pass

    window.events.shown += on_shown

# 在创建 settings 窗口后调用：

# settings_window = webview.create_window('设置', 'settings.html', ...)

# setup_webview2_auto_permissions(settings_window)

# 修复 Windows 开机自启时工作目录为 C:\Windows\System32 导致无法打开的问题

if getattr(sys, "frozen", False):

    os.chdir(os.path.dirname(os.path.abspath(sys.executable)))

else:

    os.chdir(os.path.dirname(os.path.abspath(__file__)))

# 若为 Windows 开机自启动唤起 (--autostart)，等待 3.5 秒确保桌面托盘与音频服务就绪

if "--autostart" in sys.argv:

    time.sleep(3.5)

try:

    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

except Exception:

    pass

user32 = ctypes.windll.user32

kernel32 = ctypes.windll.kernel32

shell32 = ctypes.windll.shell32

dwmapi = getattr(ctypes.windll, "dwmapi", None)

try:

    shell32.SetCurrentProcessExplicitAppUserModelID("Aura.Prism.1.0")

except Exception:

    pass

def get_exe_dir() -> str:

    if getattr(sys, "frozen", False):

        return os.path.dirname(sys.executable)

    return os.path.dirname(os.path.abspath(__file__))

EXE_BASE_DIR = get_exe_dir()

ASSETS_DIR = os.path.join(EXE_BASE_DIR, "thefen_assets")

DEFAULT_PRESETS_DIR = os.path.join(EXE_BASE_DIR, "thefen_default_presets")

os.makedirs(ASSETS_DIR, exist_ok=True)

os.makedirs(DEFAULT_PRESETS_DIR, exist_ok=True)

APP_DATA_DIR = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism")

os.makedirs(APP_DATA_DIR, exist_ok=True)

CONFIG_FILE = os.path.join(APP_DATA_DIR, "player_config.json")

# 兼容迁移：若 AuraPrism 尚无配置但旧 ThefenMediaPlayer 存在配置，自动复制迁移过来

try:

    _legacy_app_data = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "ThefenMediaPlayer")

    _legacy_cfg = os.path.join(_legacy_app_data, "player_config.json")

    if not os.path.exists(CONFIG_FILE) and os.path.exists(_legacy_cfg):

        import shutil

        shutil.copy2(_legacy_cfg, CONFIG_FILE)

except Exception:

    pass

# ================= 播放页窗口位置与尺寸记忆持久化 =================

class POINT2(ctypes.Structure):

    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

class RECT(ctypes.Structure):

    _fields_ = [

        ("left", wintypes.LONG),

        ("top", wintypes.LONG),

        ("right", wintypes.LONG),

        ("bottom", wintypes.LONG)

    ]

class MONITORINFO_LOCAL(ctypes.Structure):

    _fields_ = [

        ("cbSize", wintypes.DWORD),

        ("rcMonitor", RECT),

        ("rcWork", RECT),

        ("dwFlags", wintypes.DWORD)

    ]

def is_window_fullscreen(hwnd: int) -> bool:

    if not hwnd or not user32.IsWindow(hwnd):

        return False

    try:

        hmon = user32.MonitorFromWindow(hwnd, 2)

        if not hmon:

            return False

        mi = MONITORINFO_LOCAL()

        mi.cbSize = ctypes.sizeof(MONITORINFO_LOCAL)

        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):

            return False

        rc = RECT()

        if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):

            return False

        return (rc.left == mi.rcMonitor.left and rc.top == mi.rcMonitor.top and

                rc.right == mi.rcMonitor.right and rc.bottom == mi.rcMonitor.bottom)

    except Exception:

        return False

def validate_or_center_window_coords(x, y, w, h, fallback_w=1280, fallback_h=820):

    """

    确保窗口完全落在当前已连接且有效的显示器工作区内。

    如果坐标落入已断开的副屏、完全处于屏幕外或不可见，自动优雅重置并居中于主显示器（Primary Monitor）。

    """

    try:

        cur_w = int(w) if w and int(w) >= 300 else fallback_w

        cur_h = int(h) if h and int(h) >= 200 else fallback_h

        if x is not None and y is not None:

            cand_x = int(x)

            cand_y = int(y)

            rect = RECT(cand_x, cand_y, cand_x + cur_w, cand_y + cur_h)

            # MONITOR_DEFAULTTONULL = 0: 仅当与实际存在的显示器有相交时才返回句柄

            hmon = user32.MonitorFromRect(ctypes.byref(rect), 0)

            if hmon:

                mi = MONITORINFO_LOCAL()

                mi.cbSize = ctypes.sizeof(MONITORINFO_LOCAL)

                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):

                    # 检查相交可视区域是否至少有 100x80 px 在屏幕内

                    ix1 = max(cand_x, mi.rcWork.left)

                    iy1 = max(cand_y, mi.rcWork.top)

                    ix2 = min(cand_x + cur_w, mi.rcWork.right)

                    iy2 = min(cand_y + cur_h, mi.rcWork.bottom)

                    if (ix2 - ix1 >= 100) and (iy2 - iy1 >= 80):

                        mw = mi.rcWork.right - mi.rcWork.left

                        mh = mi.rcWork.bottom - mi.rcWork.top

                        if cur_w >= mw - 10 or cur_h >= mh - 10:

                            cur_w = min(fallback_w, mw - 60)

                            cur_h = min(fallback_h, mh - 60)

                            cand_x = mi.rcWork.left + max(0, (mw - cur_w) // 2)

                            cand_y = mi.rcWork.top + max(0, (mh - cur_h) // 2)

                        else:

                            cand_x = max(mi.rcWork.left, min(cand_x, mi.rcWork.right - cur_w))

                            cand_y = max(mi.rcWork.top, min(cand_y, mi.rcWork.bottom - cur_h))

                        return cand_x, cand_y, cur_w, cur_h

    except Exception:

        pass

    # 回退：居中显示于主屏幕 (MONITOR_DEFAULTTOPRIMARY = 1)

    try:

        hmon_pri = user32.MonitorFromWindow(0, 1)

        if hmon_pri:

            mi = MONITORINFO_LOCAL()

            mi.cbSize = ctypes.sizeof(MONITORINFO_LOCAL)

            if user32.GetMonitorInfoW(hmon_pri, ctypes.byref(mi)):

                mw = mi.rcWork.right - mi.rcWork.left

                mh = mi.rcWork.bottom - mi.rcWork.top

                target_w = min(int(w) if w and int(w) >= 300 else fallback_w, mw - 60)

                target_h = min(int(h) if h and int(h) >= 200 else fallback_h, mh - 60)

                cx = mi.rcWork.left + max(0, (mw - target_w) // 2)

                cy = mi.rcWork.top + max(0, (mh - target_h) // 2)

                return cx, cy, target_w, target_h

    except Exception:

        pass

    return 100, 100, fallback_w, fallback_h

# ================= Windows CoreAudio 系统主音量控制接口 =================

CLSCTX_ALL = 23

CLSCTX_INPROC_SERVER = 1

class GUID(ctypes.Structure):

    _fields_ = [

        ('Data1', wintypes.DWORD),

        ('Data2', wintypes.WORD),

        ('Data3', wintypes.WORD),

        ('Data4', ctypes.c_byte * 8)

    ]

    def __init__(self, s=None):

        super().__init__()

        if s:

            import uuid

            u = uuid.UUID(s)

            self.Data1 = u.time_low

            self.Data2 = u.time_mid

            self.Data3 = u.time_hi_version

            self.Data4 = (ctypes.c_byte * 8)(*u.bytes[8:])

CLSID_MMDeviceEnumerator = GUID('{BCDE0395-E52F-467C-8E3D-C4579291692E}')

IID_IMMDeviceEnumerator = GUID('{A95664D2-9614-4F35-A746-DE8DB63617E6}')

IID_IAudioEndpointVolume = GUID('{5CDF2C82-841E-4546-9722-0CF74078229A}')

def get_system_master_volume() -> float:

    try:

        ctypes.windll.ole32.CoInitialize(None)

        deviceEnumerator = ctypes.c_void_p()

        hr = ctypes.windll.ole32.CoCreateInstance(

            ctypes.byref(CLSID_MMDeviceEnumerator),

            None,

            CLSCTX_INPROC_SERVER,

            ctypes.byref(IID_IMMDeviceEnumerator),

            ctypes.byref(deviceEnumerator)

        )

        if hr != 0:

            return 0.5

        vtbl_enum = ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        GetDefaultAudioEndpoint_proto = ctypes.WINFUNCTYPE(

            wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)

        )

        defaultDevice = ctypes.c_void_p()

        hr = GetDefaultAudioEndpoint_proto(vtbl_enum[4])(deviceEnumerator, 0, 1, ctypes.byref(defaultDevice))

        if hr != 0:

            return 0.5

        vtbl_device = ctypes.cast(defaultDevice, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        Activate_proto = ctypes.WINFUNCTYPE(

            wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)

        )

        endpointVolume = ctypes.c_void_p()

        hr = Activate_proto(vtbl_device[3])(defaultDevice, ctypes.byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None, ctypes.byref(endpointVolume))

        if hr != 0:

            return 0.5

        vtbl_vol = ctypes.cast(endpointVolume, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        GetMasterVolumeLevelScalar_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))

        cur_vol = ctypes.c_float()

        hr = GetMasterVolumeLevelScalar_proto(vtbl_vol[9])(endpointVolume, ctypes.byref(cur_vol))

        if hr == 0:

            return float(cur_vol.value)

    except Exception:

        pass

    return 0.5

def set_system_master_volume(level: float) -> bool:

    try:

        level = max(0.0, min(1.0, float(level)))

        ctypes.windll.ole32.CoInitialize(None)

        deviceEnumerator = ctypes.c_void_p()

        hr = ctypes.windll.ole32.CoCreateInstance(

            ctypes.byref(CLSID_MMDeviceEnumerator),

            None,

            CLSCTX_INPROC_SERVER,

            ctypes.byref(IID_IMMDeviceEnumerator),

            ctypes.byref(deviceEnumerator)

        )

        if hr != 0:

            return False

        vtbl_enum = ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        GetDefaultAudioEndpoint_proto = ctypes.WINFUNCTYPE(

            wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)

        )

        defaultDevice = ctypes.c_void_p()

        hr = GetDefaultAudioEndpoint_proto(vtbl_enum[4])(deviceEnumerator, 0, 1, ctypes.byref(defaultDevice))

        if hr != 0:

            return False

        vtbl_device = ctypes.cast(defaultDevice, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        Activate_proto = ctypes.WINFUNCTYPE(

            wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)

        )

        endpointVolume = ctypes.c_void_p()

        hr = Activate_proto(vtbl_device[3])(defaultDevice, ctypes.byref(IID_IAudioEndpointVolume), CLSCTX_ALL, None, ctypes.byref(endpointVolume))

        if hr != 0:

            return False

        vtbl_vol = ctypes.cast(endpointVolume, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

        SetMasterVolumeLevelScalar_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p)

        hr = SetMasterVolumeLevelScalar_proto(vtbl_vol[7])(endpointVolume, ctypes.c_float(level), None)

        return (hr == 0)

    except Exception:

        pass

    return False

class WINDOWPLACEMENT_LOCAL(ctypes.Structure):

    _fields_ = [

        ("length", wintypes.UINT),

        ("flags", wintypes.UINT),

        ("showCmd", wintypes.UINT),

        ("ptMinPosition", POINT2),

        ("ptMaxPosition", POINT2),

        ("rcNormalPosition", RECT),

    ]

def safe_write_json_file(file_path: str, data: dict, max_retries: int = 5) -> bool:
    """Windows 下防锁死、防 WinError 5 的原子/安全文件写入器"""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
    except Exception:
        pass

    tmp_p = f"{file_path}.tmp_{os.getpid()}_{int(time.time()*1000)}"
    try:
        with open(tmp_p, "w", encoding="utf-8") as wf:
            json.dump(data, wf, ensure_ascii=False, indent=2)
            wf.flush()
            try:
                os.fsync(wf.fileno())
            except Exception:
                pass
    except Exception:
        tmp_p = None

    if tmp_p and os.path.isfile(tmp_p):
        for attempt in range(max_retries):
            try:
                os.replace(tmp_p, file_path)
                return True
            except OSError:
                time.sleep(0.04 * (attempt + 1))
        try:
            with open(file_path, "w", encoding="utf-8") as wf:
                json.dump(data, wf, ensure_ascii=False, indent=2)
                wf.flush()
                try:
                    os.fsync(wf.fileno())
                except Exception:
                    pass
            try:
                os.remove(tmp_p)
            except Exception:
                pass
            return True
        except Exception:
            pass

    for attempt in range(max_retries):
        try:
            with open(file_path, "w", encoding="utf-8") as wf:
                json.dump(data, wf, ensure_ascii=False, indent=2)
                wf.flush()
                try:
                    os.fsync(wf.fileno())
                except Exception:
                    pass
            return True
        except OSError:
            time.sleep(0.05 * (attempt + 1))
    return False

def persist_player_config(updates: dict):
    """安全持久化播放器配置文件，确保无论保存任何设置，windowRect 和关键键值永不丢失"""
    cur = {}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as rf:
                cur = json.load(rf)
        except Exception:
            cur = {}
    if not isinstance(cur, dict):
        cur = {}

    cur.update(updates)

    # 关键保障：保证 settings、version 与 lyricOffsetMs 永远完整存在，绝不被窗口尺寸持久化抹除
    if "settings" not in cur or not isinstance(cur["settings"], dict) or len(cur["settings"]) <= 1:
        cur["settings"] = dict(bridge.LATEST_SETTINGS) if hasattr(bridge, "LATEST_SETTINGS") and bridge.LATEST_SETTINGS else dict(bridge.FACTORY_DEFAULT_SETTINGS)
    elif hasattr(bridge, "LATEST_SETTINGS") and isinstance(bridge.LATEST_SETTINGS, dict) and len(bridge.LATEST_SETTINGS) > 0:
        cur["settings"] = {**cur["settings"], **bridge.LATEST_SETTINGS}

    if "version" not in cur:
        cur["version"] = 10
    if "lyricOffsetMs" not in cur:
        cur["lyricOffsetMs"] = getattr(bridge, "LATEST_OFFSET_MS", 0)

    # 严格保护 activePresetName 不丢失
    active_p = cur.get("activePresetName") or (cur["settings"].get("activePresetName") if isinstance(cur.get("settings"), dict) else "") or getattr(bridge, "LATEST_SETTINGS", {}).get("activePresetName", "")
    if active_p:
        cur["activePresetName"] = active_p
        if isinstance(cur.get("settings"), dict):
            cur["settings"]["activePresetName"] = active_p

    if "playerWinBounds" in updates and isinstance(cur.get("settings"), dict):
        cur["settings"]["playerWinBounds"] = updates["playerWinBounds"]
    if "windowRect" in updates:
        cur["windowRect"] = updates["windowRect"]
        if isinstance(cur.get("settings"), dict):
            cur["settings"]["windowRect"] = updates["windowRect"]
    elif "windowRect" in cur:
        if isinstance(cur.get("settings"), dict):
            cur["settings"]["windowRect"] = cur["windowRect"]
    try:
        safe_write_json_file(CONFIG_FILE, cur)
        bridge.LAST_CONFIG_MTIME = os.path.getmtime(CONFIG_FILE)
        inst_cfg = os.path.join(EXE_BASE_DIR, "player_config.json")
        if os.path.abspath(inst_cfg) != os.path.abspath(CONFIG_FILE) and os.path.isdir(EXE_BASE_DIR):
            safe_write_json_file(inst_cfg, cur)
    except Exception:
        pass

def capture_player_window_bounds(hwnd: int) -> dict:

    """抓取播放器窗口当前的绝对屏幕物理坐标、尺寸与所在显示器"""

    if not hwnd or not user32.IsWindow(hwnd):

        return None

    # 最小化、全屏中或最大化时，坚决不覆盖保存普通窗口还原态位置

    if user32.IsIconic(hwnd) or is_window_fullscreen(hwnd) or user32.IsZoomed(hwnd):

        return None

    rc = RECT()

    if user32.GetWindowRect(hwnd, ctypes.byref(rc)):

        w = int(rc.right - rc.left)

        h = int(rc.bottom - rc.top)

        x = int(rc.left)

        y = int(rc.top)

        if w >= 480 and h >= 420:

            hmon = user32.MonitorFromWindow(hwnd, 2)

            mon_rect = None

            if hmon:

                mi = MONITORINFO_LOCAL()

                mi.cbSize = ctypes.sizeof(MONITORINFO_LOCAL)

                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):

                    mon_rect = {

                        "left": mi.rcMonitor.left,

                        "top": mi.rcMonitor.top,

                        "right": mi.rcMonitor.right,

                        "bottom": mi.rcMonitor.bottom

                    }

            return {

                "w": w,

                "h": h,

                "x": x,

                "y": y,

                "monitor_rect": mon_rect,

                "is_fullscreen": False

            }

    return None

def record_player_window_state(hwnd: int):
    """记录窗口位置与最大化/全屏状态（全屏退出或最大化退出统一记忆为最大化）"""
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        is_max = bool(user32.IsZoomed(hwnd) or is_window_fullscreen(hwnd))
        if is_max:
            b = bridge.LATEST_SETTINGS.get("playerWinBounds")
            if not isinstance(b, dict):
                b = {}
            b["is_maximized"] = True
            bridge.LATEST_SETTINGS["playerWinBounds"] = b
            wr = bridge.LATEST_SETTINGS.get("windowRect")
            if not isinstance(wr, dict):
                wr = {}
            wr["is_maximized"] = True
            bridge.LATEST_SETTINGS["windowRect"] = wr
            persist_player_config({
                "playerWinBounds": b,
                "windowRect": wr
            })
        else:
            save_player_window_geometry(hwnd)
    except Exception:
        pass

def save_player_window_geometry(hwnd: int):
    try:
        b = capture_player_window_bounds(hwnd)
        if b:
            b["is_maximized"] = False
            bridge.LATEST_SETTINGS["playerWinBounds"] = b
            wr = {"x": b["x"], "y": b["y"], "width": b["w"], "height": b["h"], "is_fullscreen": False, "is_maximized": False}
            bridge.LATEST_SETTINGS["windowRect"] = wr
            persist_player_config({
                "playerWinBounds": b,
                "windowRect": wr
            })
    except Exception:
        pass

def start_player_geometry_daemon():
    def _loop():
        last_rect = None
        last_is_max = None
        while True:
            try:
                hwnd = user32.FindWindowW(None, "Aura Prism")
                if hwnd and user32.IsWindow(hwnd):
                    is_max = bool(user32.IsZoomed(hwnd) or is_window_fullscreen(hwnd))
                    if is_max:
                        if last_is_max is not True:
                            last_is_max = True
                            record_player_window_state(hwnd)
                    elif not user32.IsIconic(hwnd):
                        last_is_max = False
                        rc = RECT()
                        if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                            cur = (rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top)
                            if cur != last_rect and cur[2] >= 480 and cur[3] >= 420:
                                last_rect = cur
                                save_player_window_geometry(hwnd)
            except Exception:
                pass
            time.sleep(1.0)
    threading.Thread(target=_loop, daemon=True).start()

def get_resource_path(rel_path: str) -> str:

    # 优先从 thefen_assets 文件夹查找用户放入的图标或默认曲绘

    asset_candidate = os.path.join(ASSETS_DIR, rel_path)

    if os.path.exists(asset_candidate):

        return asset_candidate

    exe_candidate = os.path.join(EXE_BASE_DIR, rel_path)

    if os.path.exists(exe_candidate):

        return exe_candidate

    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):

        bundled_asset = os.path.join(sys._MEIPASS, "thefen_assets", rel_path)

        if os.path.exists(bundled_asset):

            return bundled_asset

        return os.path.join(sys._MEIPASS, rel_path)

    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)

def get_system_desktop_dir() -> str:

    try:

        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)

        if shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value and os.path.isdir(buf.value):

            return os.path.normpath(buf.value)

    except Exception:

        pass

    return os.path.normpath(os.path.join(str(Path.home()), "Desktop"))

SYSTEM_DESKTOP_DIR = get_system_desktop_dir()

# ================= 电脑安装显卡检测引擎与硬件加速配置 =================

# ================= 电脑真实物理显卡检测引擎与 GPU 硬件加速管线 =================

def detect_system_gpus() -> dict:

    """精准检测主板物理 PCI 总线硬件显卡，结合注册表 64 位 qwMemorySize 彻底消除 WMI 4GB 显存截断错误"""

    gpus = []

    try:

        ps_cmd = (

            "$regGpus = @{}; "

            "try { "

            r"  Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\000*' -ErrorAction SilentlyContinue | ForEach-Object { "

            "    $d = $_.DriverDesc; "

            "    if ($d) { "

            "      $regGpus[$d] = @{ "

            "        pnp = $_.MatchingDeviceId; "

            "        vram = $_.'HardwareInformation.qwMemorySize'; "

            "        driver = $_.DriverVersion; "

            "        provider = $_.ProviderName "

            "      } "

            "    } "

            "  } "

            "} catch {}; "

            "$wmi = Get-CimInstance Win32_VideoController | Select-Object Caption, AdapterRAM, DriverVersion, PNPDeviceID; "

            "$res = @(); "

            "foreach ($w in $wmi) { "

            "  $name = $w.Caption; "

            "  if (-not $name) { continue }; "

            "  $lower = $name.ToLower(); "

            "  if ($lower -match 'virtual|gameviewer|todesk|sunlogin|parsec|spacedesk|iddcx|usbmmidd|twomon|splashtop|mirage|rdp|basic display|basic render') { continue }; "

            "  $r = $regGpus[$name]; "

            "  $pnpId = if ($w.PNPDeviceID) { $w.PNPDeviceID } else { $r.pnp }; "

            "  if (-not ($pnpId -match '^PCI\\')) { continue }; "

            "  $vBytes = $null; "

            "  if ($r -and $r.vram) { $vBytes = [int64]$r.vram } elseif ($w.AdapterRAM) { $vBytes = [int64]$w.AdapterRAM }; "

            "  $isIgpu = ($lower -match 'intel|uhd|iris|hd graphics') -or ($lower -match 'radeon\\(tm\\)' -and -not $vBytes) -or ($r.provider -match 'Intel' -and -not ($lower -match 'arc')); "

            "  if (-not $isIgpu -and $vBytes -gt 0) { $isIgpu = $false }; "

            "  $ramMb = 0; "

            "  if (-not $isIgpu -and $vBytes) { $ramMb = [math]::Round($vBytes / 1048576) }; "

            "  $drv = if ($r.driver) { $r.driver } else { $w.DriverVersion }; "

            "  $res += [PSCustomObject]@{ name = $name; ram_mb = $ramMb; is_igpu = [bool]$isIgpu; driver = [string]$drv }; "

            "}; "

            "$res | ConvertTo-Json -Compress"

        )

        res = subprocess.run(

            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],

            capture_output=True, timeout=5, creationflags=0x08000000

        )

        out_str = ""

        if res.returncode == 0 and res.stdout:

            try:

                out_str = res.stdout.decode("utf-8")

            except Exception:

                try:

                    out_str = res.stdout.decode("gbk", errors="ignore")

                except Exception:

                    out_str = res.stdout.decode("latin1", errors="ignore")

        if out_str.strip():

            data = json.loads(out_str.strip())

            if isinstance(data, dict):

                data = [data]

            seen_names = set()

            for item in data:

                name = str(item.get("name") or "").strip()

                if not name or name in seen_names:

                    continue

                seen_names.add(name)

                gpus.append({

                    "name": name,

                    "ram_mb": int(item.get("ram_mb") or 0),

                    "is_igpu": bool(item.get("is_igpu")),

                    "driver": str(item.get("driver") or "").strip()

                })

    except Exception:

        pass

    def gpu_rank(g):

        return (0 if g["is_igpu"] else 1, g.get("ram_mb", 0))

    sorted_gpus = sorted(gpus, key=gpu_rank)

    worst = sorted_gpus[0] if sorted_gpus else None   # 最弱真实核显（节能）

    best = sorted_gpus[-1] if sorted_gpus else None    # 最强真实独显（高性能）

    return {

        "gpus": gpus,

        "best": best,

        "worst": worst

    }

SYSTEM_GPUS_DATA = detect_system_gpus()

def configure_windows_gpu_preference(gpu_enabled: bool, gpu_device: str):

    """向 Windows 显卡首选项与 DirectX 注册表写入强效偏好"""

    try:

        pref_val = 0

        if gpu_enabled:

            worst_name = SYSTEM_GPUS_DATA.get("worst", {}).get("name", "") if SYSTEM_GPUS_DATA.get("worst") else ""

            if gpu_device == "low-power":

                pref_val = 1

            elif gpu_device in ("high-performance", "default"):

                pref_val = 2

            elif gpu_device and gpu_device == worst_name:

                pref_val = 1

            else:

                pref_val = 2

        key_path = r"Software\Microsoft\DirectX\UserGpuPreferences"

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:

            exe_list = [sys.executable]

            for name in ("AuraPrism.exe", "AuraPrismSettings.exe", "AuraPrismDesktopLyric.exe", "AuraPrismTaskbarLyric.exe", "AuraPrismCapsulePlayer.exe", "ThefenCapsule.exe", "AuraPrismRecap.exe", "ThefenSummary.exe"):

                p = os.path.join(EXE_BASE_DIR, name)

                if os.path.exists(p):

                    exe_list.append(p)

            for ep in exe_list:

                winreg.SetValueEx(k, os.path.normpath(ep), 0, winreg.REG_SZ, f"GpuPreference={pref_val};Auto=false;")

    except Exception:

        pass

def apply_gpu_flags():

    """强制开启硬件 DirectComposition 交换链与 0 拷贝渲染，彻底禁用 CPU 软件降级"""

    gpu_enabled = True

    gpu_device = "default"

    if os.path.exists(CONFIG_FILE):

        try:

            with open(CONFIG_FILE, "r", encoding="utf-8") as f:

                cfg = json.load(f)

                s = cfg.get("settings", cfg)

                gpu_enabled = bool(s.get("gpuAccelEnabled", True))

                gpu_device = str(s.get("gpuDevice", "default"))

        except Exception:

            pass

    configure_windows_gpu_preference(gpu_enabled, gpu_device)

    args = []

    if not gpu_enabled:

        args.extend([

            "--disable-gpu",

            "--disable-gpu-compositing",

            "--disable-background-timer-throttling",

            "--disable-backgrounding-occluded-windows",

            "--disable-renderer-backgrounding",

            "--disable-features=CalculateNativeWinOcclusion,IntensiveWakeupThrottling"

        ])

    else:

        args.extend([

            "--ignore-gpu-blocklist",

            "--use-angle=d3d11",

            "--disable-gpu-watchdog",

            "--disable-background-timer-throttling",

            "--disable-backgrounding-occluded-windows",

            "--disable-renderer-backgrounding",

            "--disable-features=UseChromeOSDirectVideoDecoder,CalculateNativeWinOcclusion,IntensiveWakeupThrottling"

        ])

    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = " ".join(args)

apply_gpu_flags()

try:

    wv2_dir = os.path.join(APP_DATA_DIR, "webview_data_main")

    os.makedirs(wv2_dir, exist_ok=True)

    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = wv2_dir

except Exception:

    pass

# ================= 子进程异步无卡顿管理器 =================

SETTINGS_PROC = None

DESKTOP_PROC = None

TASKBAR_PROC = None

CAPSULE_PROC = None

_PROC_LOCK = threading.Lock()

_TRAY_SYNC_CALLBACK = None

def _build_child_cmd(exe_name: str, py_name: str) -> list:

    pid_str = str(os.getpid())

    # 优先检测当前指定 exe，其次检测 AuraPrism / Thefen 互换前缀 exe

    candidates = [exe_name]

    if "Thefen" in exe_name:

        candidates.append(exe_name.replace("Thefen", "AuraPrism"))

    elif "AuraPrism" in exe_name:

        candidates.append(exe_name.replace("AuraPrism", "Thefen"))

    for cand in candidates:

        p = os.path.join(EXE_BASE_DIR, cand)

        if os.path.exists(p):

            return [p, "--parent-pid", pid_str]

    if getattr(sys, "frozen", False):

        if "recap" in exe_name.lower() or "recap" in py_name.lower():

            recap_exe = os.path.join(EXE_BASE_DIR, "AuraPrismRecap.exe")

            if os.path.isfile(recap_exe):

                return [recap_exe, "--parent-pid", pid_str]

            return [sys.executable, "--recap", "--parent-pid", pid_str]

        if "capsule" in exe_name.lower() or "capsule" in py_name.lower():

            capsule_exe = os.path.join(EXE_BASE_DIR, "AuraPrismCapsulePlayer.exe")

            if os.path.isfile(capsule_exe):

                return [capsule_exe, "--parent-pid", pid_str]

            return [sys.executable, "--capsule", "--parent-pid", pid_str]

    py_path = os.path.join(EXE_BASE_DIR, py_name)

    return [sys.executable, py_path, "--parent-pid", pid_str]

def _is_settings_hwnd_ready(hwnd: int) -> bool:
    try:
        if not hwnd:
            return False
        user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        user32.GetPropW.restype = ctypes.c_void_p
        return bool(user32.GetPropW(wintypes.HWND(hwnd), "AuraPrismSettingsReady"))
    except Exception:
        return False

_SETTINGS_SHOW_EVENT_HANDLE = None
_SETTINGS_WAKE_THREAD_ACTIVE = False
WM_SHOW_SETTINGS = 0x8412

def _signal_settings_show_event():
    global _SETTINGS_SHOW_EVENT_HANDLE
    try:
        if not _SETTINGS_SHOW_EVENT_HANDLE:
            _SETTINGS_SHOW_EVENT_HANDLE = kernel32.CreateEventW(None, False, False, "Global\\AuraPrism_Settings_ShowNow_Event")
        if _SETTINGS_SHOW_EVENT_HANDLE:
            kernel32.SetEvent(_SETTINGS_SHOW_EVENT_HANDLE)
    except Exception:
        pass

def _kill_proc_tree(proc_ref):
    if not proc_ref:
        return
    try:
        pid = getattr(proc_ref, "pid", None)
        if pid:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, creationflags=0x08000000, timeout=3)
    except Exception:
        pass
    try:
        proc_ref.kill()
    except Exception:
        pass

def _wake_settings_hwnd(hwnd: int):
    if not hwnd or not user32.IsWindow(hwnd):
        return
    _signal_settings_show_event()
    try:
        user32.PostMessageW(hwnd, WM_SHOW_SETTINGS, 0, 0)
    except Exception:
        pass
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        else:
            user32.ShowWindow(hwnd, 9)
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    try:
        bridge.broadcast_ws_event({"type": "settings_window_shown"})
    except Exception:
        pass

def launch_settings_process(start_hidden=False):
    global SETTINGS_PROC, _SETTINGS_WAKE_THREAD_ACTIVE
    with _PROC_LOCK:
        if not start_hidden:
            _signal_settings_show_event()

        hwnd = user32.FindWindowW(None, "Aura Prism 设置")
        if hwnd:
            if not start_hidden:
                if _is_settings_hwnd_ready(hwnd):
                    _wake_settings_hwnd(hwnd)
                    return
                # 窗口已建但仍在渲染首屏，必须继续等待就绪后弹出，绝不吞掉用户点击
                try:
                    user32.PostMessageW(hwnd, WM_SHOW_SETTINGS, 0, 0)
                except Exception:
                    pass
                if not _SETTINGS_WAKE_THREAD_ACTIVE:
                    _SETTINGS_WAKE_THREAD_ACTIVE = True
                    def _wait_existing_ready(_h=hwnd):
                        global _SETTINGS_WAKE_THREAD_ACTIVE
                        try:
                            for _ in range(95):
                                if not user32.IsWindow(_h):
                                    break
                                if _is_settings_hwnd_ready(_h):
                                    _wake_settings_hwnd(_h)
                                    return
                                time.sleep(0.1)
                        finally:
                            _SETTINGS_WAKE_THREAD_ACTIVE = False
                    threading.Thread(target=_wait_existing_ready, daemon=True).start()
            return

        if SETTINGS_PROC and SETTINGS_PROC.poll() is not None:
            SETTINGS_PROC = None

        if SETTINGS_PROC and SETTINGS_PROC.poll() is None:
            if not start_hidden and not _SETTINGS_WAKE_THREAD_ACTIVE:
                _SETTINGS_WAKE_THREAD_ACTIVE = True
                def _wait_prewarm_and_wake(proc_ref):
                    global SETTINGS_PROC, _SETTINGS_WAKE_THREAD_ACTIVE
                    try:
                        sent_once_after_hwnd = False
                        for _ in range(95):
                            h = user32.FindWindowW(None, "Aura Prism 设置")
                            if h and not sent_once_after_hwnd:
                                _signal_settings_show_event()
                                try:
                                    user32.PostMessageW(h, WM_SHOW_SETTINGS, 0, 0)
                                except Exception:
                                    pass
                                sent_once_after_hwnd = True
                            if h and _is_settings_hwnd_ready(h):
                                _wake_settings_hwnd(h)
                                return
                            if proc_ref.poll() is not None:
                                break
                            time.sleep(0.1)
                        try:
                            h = user32.FindWindowW(None, "Aura Prism 设置")
                            if h and _is_settings_hwnd_ready(h):
                                _wake_settings_hwnd(h)
                                return
                        except Exception:
                            pass
                        _kill_proc_tree(proc_ref)
                        with _PROC_LOCK:
                            if SETTINGS_PROC is proc_ref:
                                SETTINGS_PROC = None
                        launch_settings_process(start_hidden=False)
                    except Exception:
                        pass
                    finally:
                        _SETTINGS_WAKE_THREAD_ACTIVE = False
                threading.Thread(target=_wait_prewarm_and_wake, args=(SETTINGS_PROC,), daemon=True).start()
            return

        try:
            cmd = _build_child_cmd("AuraPrismSettings.exe", "settings_main.py")
            bounds = bridge.LATEST_SETTINGS.get("settingsWinBounds")
            if isinstance(bounds, dict):
                cmd.extend([
                    "--width", str(bounds.get("w", 1020)),
                    "--height", str(bounds.get("h", 680)),
                    "--x", str(bounds.get("x", 200)),
                    "--y", str(bounds.get("y", 150))
                ])
            try:
                rgb_str = str(getattr(bridge, "LATEST_THEME_RGB", "") or "")
                parts = [int(x.strip()) for x in rgb_str.split(",") if x.strip()]
                if len(parts) >= 3:
                    acc_arg = "#" + "".join(f"{max(0, min(255, c)):02x}" for c in parts[:3])
                    cmd.extend(["--accent", acc_arg])
            except Exception:
                pass
            if start_hidden:
                cmd.append("--start-hidden")
            SETTINGS_PROC = subprocess.Popen(cmd, cwd=EXE_BASE_DIR, creationflags=0x08000000)
        except Exception:
            pass

def _reap_proc_async(proc):

    """后台快速回收子进程，避免僵尸进程或后台死等引发卡顿"""

    if not proc:

        return

    def _reap():

        try:

            proc.wait(timeout=0.5)

        except Exception:

            for _fn in ("terminate", "kill"):

                try:

                    getattr(proc, _fn)()

                    proc.wait(timeout=0.5)

                    return

                except Exception:

                    pass

    threading.Thread(target=_reap, daemon=True).start()

# 「再打开」门控：哪个子窗口刚被我们命令关闭但句柄还没消失，

# 就不允许立刻重新拉起（否则新进程必撞旧实例的单例 mutex 而静默退出）。

_CLOSE_GATES = {"desktop": 0.0, "taskbar": 0.0, "capsule": 0.0}
_CLOSING_PROCS = {}

def _request_close_child(kind: str, window_title: str, attr_name: str):

    """关闭子窗口：只发异步信号，不等 WebView2 析构，卡顿归零；

    同时挂上门控，等句柄真正消失的后台线程才把它解开。"""

    global DESKTOP_PROC, TASKBAR_PROC, CAPSULE_PROC

    hwnd = user32.FindWindowW(None, window_title)

    proc = globals().get(attr_name)

    if hwnd:

        user32.ShowWindowAsync(hwnd, 0)            # 跨进程纯异步隐藏

        user32.PostMessageW(hwnd, 0x0010, 0, 0)    # WM_CLOSE，WebView2 自然释放图层

    if proc is not None:

        globals()[attr_name] = None
        _CLOSING_PROCS[kind] = proc

        _reap_proc_async(proc)

    def _wait_gone():

        deadline = time.time() + 2.5

        while time.time() < deadline:

            p_old = _CLOSING_PROCS.get(kind)
            proc_gone = (p_old is None) or (p_old.poll() is not None)
            if not user32.FindWindowW(None, window_title) and proc_gone:

                _CLOSE_GATES[kind] = 0.0

                return

            time.sleep(0.06)

        _CLOSE_GATES[kind] = 0.0   # 超时兜底也放行，避免永久卡死无法打开

    _CLOSE_GATES[kind] = time.time()

    threading.Thread(target=_wait_gone, daemon=True).start()

def _should_skip_open(kind: str, window_title: str) -> bool:

    """门控生效中（旧窗口还没死透）则跳过本次打开，避免撞 mutex 自杀"""

    return _CLOSE_GATES.get(kind, 0.0) > 0.0

def _launch_child(exe_name: str, py_name: str):

    try:

        cmd = _build_child_cmd(exe_name, py_name)

        return subprocess.Popen(cmd, cwd=EXE_BASE_DIR, creationflags=0x08000000)

    except Exception:

        return None

def _graceful_terminate_proc(proc):

    """保留兼容：纯后台兜底回收，绝不阻塞调用线程"""

    _reap_proc_async(proc)

def _launch_when_ready(kind: str, exe_name: str, py_name: str, title: str):

    """在旧实例退出后异步接管拉起新实例，彻底杜绝快速开关时请求丢失导致打不开"""

    def _run():

        for _ in range(25):

            p_old = _CLOSING_PROCS.get(kind)
            proc_gone = (p_old is None) or (p_old.poll() is not None)
            if not user32.FindWindowW(None, title) and proc_gone:

                break

            time.sleep(0.06)

        p_old = _CLOSING_PROCS.get(kind)
        if p_old is not None and p_old.poll() is None:
            try:
                p_old.kill()
            except Exception:
                pass
            if getattr(sys, "frozen", False):
                try:
                    subprocess.run(f'taskkill /F /IM "{exe_name}" >nul 2>&1', shell=True)
                except Exception:
                    pass
        _CLOSING_PROCS[kind] = None
        _CLOSE_GATES[kind] = 0.0

        with _PROC_LOCK:

            s = bridge.LATEST_SETTINGS

            key = "dtEnabled" if kind == "desktop" else ("tbEnabled" if kind == "taskbar" else "capsuleEnabled")

            want = bool(s.get(key, False))

            if want:

                h_now = user32.FindWindowW(None, title)

                if not h_now:

                    proc = _launch_child(exe_name, py_name)

                    if kind == "desktop":

                        globals()["DESKTOP_PROC"] = proc

                    elif kind == "taskbar":

                        globals()["TASKBAR_PROC"] = proc

                    else:

                        globals()["CAPSULE_PROC"] = proc

                    if _TRAY_SYNC_CALLBACK:

                        try: _TRAY_SYNC_CALLBACK()

                        except Exception: pass

    threading.Thread(target=_run, daemon=True).start()

def _sync_child_workers_async(dt_want: bool, tb_want: bool, cap_want: bool = False):

    """非阻塞进程管理器：关闭只发异步信号不等待；快速反复开关时排队可靠接管"""

    def _worker():

        global DESKTOP_PROC, TASKBAR_PROC, CAPSULE_PROC

        with _PROC_LOCK:

            # 1. 桌面歌词子进程管理

            if dt_want:

                if _should_skip_open("desktop", "Thefen Desktop Lyric Host"):
                    _launch_when_ready("desktop", "AuraPrismDesktopLyric.exe", "desktop_main.py", "Thefen Desktop Lyric Host")
                else:
                    alive = (DESKTOP_PROC is not None and DESKTOP_PROC.poll() is None) or bool(user32.FindWindowW(None, "Thefen Desktop Lyric Host"))
                    if not alive:
                        DESKTOP_PROC = _launch_child("AuraPrismDesktopLyric.exe", "desktop_main.py")

            else:

                _request_close_child("desktop", "Thefen Desktop Lyric Host", "DESKTOP_PROC")

            # 2. 任务栏歌词子进程管理

            if tb_want:

                if _should_skip_open("taskbar", "Thefen Taskbar Lyric Host"):
                    _launch_when_ready("taskbar", "AuraPrismTaskbarLyric.exe", "taskbar_main.py", "Thefen Taskbar Lyric Host")
                else:
                    alive = (TASKBAR_PROC is not None and TASKBAR_PROC.poll() is None) or bool(user32.FindWindowW(None, "Thefen Taskbar Lyric Host"))
                    if not alive:
                        TASKBAR_PROC = _launch_child("AuraPrismTaskbarLyric.exe", "taskbar_main.py")

            else:

                _request_close_child("taskbar", "Thefen Taskbar Lyric Host", "TASKBAR_PROC")

            # 3. 灵动胶囊子进程管理

            if cap_want:
                if _should_skip_open("capsule", "Aura Prism Capsule Host") or _should_skip_open("capsule", "Thefen Capsule Host"):
                    _launch_when_ready("capsule", "AuraPrismCapsulePlayer.exe", "capsule_window.py", "Aura Prism Capsule Host")
                else:
                    alive = (CAPSULE_PROC is not None and CAPSULE_PROC.poll() is None) or bool(user32.FindWindowW(None, "Aura Prism Capsule Host")) or bool(user32.FindWindowW(None, "Thefen Capsule Host"))
                    if not alive:
                        CAPSULE_PROC = _launch_child("AuraPrismCapsulePlayer.exe", "capsule_window.py")
            else:
                _request_close_child("capsule", "Aura Prism Capsule Host", "CAPSULE_PROC")
                _request_close_child("capsule", "Thefen Capsule Host", "CAPSULE_PROC")

        if _TRAY_SYNC_CALLBACK:

            try:

                _TRAY_SYNC_CALLBACK()

            except Exception:

                pass

    threading.Thread(target=_worker, daemon=True).start()

def resolve_target_save_dir(custom_dir: str = "") -> str:

    path_str = (custom_dir or "").strip()

    if not path_str and os.path.exists(CONFIG_FILE):

        try:

            with open(CONFIG_FILE, "r", encoding="utf-8") as f:

                cfg = json.load(f)

                s = cfg.get("settings", cfg)

                path_str = (s.get("saveFolderPath") or "").strip()

        except Exception:

            pass

    if path_str and os.path.isdir(path_str):

        return os.path.normpath(path_str)

    return SYSTEM_DESKTOP_DIR

class PlayerHostAPI:

    def open_recap_window(self):

        """打开听歌统计独立视窗"""

        def _open():

            try:

                hwnd = user32.FindWindowW(None, "Aura Prism - 听歌统计") or user32.FindWindowW(None, "Aura Prism - 今日听歌小结")

                if hwnd:

                    user32.SetForegroundWindow(hwnd)

                    user32.ShowWindow(hwnd, 9)

                    return

                cmd = _build_child_cmd("AuraPrismRecap.exe", "recap_window.py")

                subprocess.Popen(cmd, cwd=EXE_BASE_DIR, creationflags=0x08000000)

            except Exception as e:

                bridge.log_bridge(f"打开听歌统计窗口异常: {e}")

        threading.Thread(target=_open, daemon=True).start()

    def export_log_file(self, folder_path: str = "") -> dict:

        """导出全维度运行时诊断报告：包含网络端口监听者、进程树、物理硬件、SMTC 媒体全量信息"""

        try:

            target_dir = resolve_target_save_dir(folder_path)

            log_filename = f"thefen_diagnostic_log_{int(time.time())}.txt"

            log_path = os.path.join(target_dir, log_filename)

            report_lines = []

            report_lines.append("=" * 70)

            report_lines.append("Thefen Media Player 运行状态与系统全维度诊断报告")

            report_lines.append(f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}")

            report_lines.append(f"当前主进程 PID: {os.getpid()} | Python: {sys.version.split()[0]}")

            report_lines.append(f"程序工作目录: {EXE_BASE_DIR}")

            report_lines.append("=" * 70)

            # 1. 网络与端口占用自检 (核心诊断：8765 端口到底被谁占了)

            report_lines.append("\n【1. 8765 WebSocket 通信端口监听诊断】")

            try:

                ps_net = (

                    "Get-NetTCPConnection -LocalPort 8765 -ErrorAction SilentlyContinue | "

                    "Select-Object LocalAddress,LocalPort,OwningProcess,State | "

                    "ForEach-Object { "

                    "  $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; "

                    "  [PSCustomObject]@{ "

                    "    Local = $_.LocalAddress + ':' + $_.LocalPort; "

                    "    State = $_.State; "

                    "    PID = $_.OwningProcess; "

                    "    Name = if ($p) { $p.ProcessName } else { 'Unknown' }; "

                    "    Path = if ($p) { $p.Path } else { 'Unknown' } "

                    "  } "

                    "} | ConvertTo-Json -Compress"

                )

                res_net = subprocess.run(

                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_net],

                    capture_output=True, text=True, timeout=3, creationflags=0x08000000

                )

                if res_net.stdout.strip():

                    report_lines.append(f"8765 端口活动占用状态:\n{res_net.stdout.strip()}")

                else:

                    report_lines.append("8765 端口当前未见监听连接 (可能 Bridge 绑定失败或服务未起)")

            except Exception as e_net:

                report_lines.append(f"端口诊断异常: {e_net}")

            # 2. 当前活动进程树状态

            report_lines.append("\n【2. Thefen 相关进程状态】")

            try:

                ps_proc = (

                    "Get-Process -Name 'Thefen*','Baidu*','python' -ErrorAction SilentlyContinue | "

                    "Select-Object Id, ProcessName, WorkingSet64, Path | ConvertTo-Json -Compress"

                )

                res_p = subprocess.run(

                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_proc],

                    capture_output=True, text=True, timeout=2.5, creationflags=0x08000000

                )

                report_lines.append(f"相关进程列表: {res_p.stdout.strip() or '无'}")

            except Exception as e_p:

                report_lines.append(f"进程检查异常: {e_p}")

            # 3. 硬件与显卡设备详细参数

            report_lines.append("\n【3. 图形硬件与显卡配置】")

            try:

                gpus = detect_system_gpus()

                for idx, g in enumerate(gpus.get("gpus", [])):

                    report_lines.append(f"GPU [{idx+1}]: {g['name']} | 显存: {g['ram_mb']}MB | 核显: {g['is_igpu']} | 驱动: {g.get('driver')}")

                report_lines.append(f"当前偏好显卡设置: {bridge.LATEST_SETTINGS.get('gpuDevice', 'default')} (硬件加速: {bridge.LATEST_SETTINGS.get('gpuAccelEnabled', True)})")

            except Exception as e_g:

                report_lines.append(f"显卡检查异常: {e_g}")

            # 4. 当前捕获的歌曲与媒体会话状态

            report_lines.append("\n【4. 当前捕获媒体元数据 (SMTC 会话状态)】")

            try:

                report_lines.append(f"播放状态: {bridge.LATEST_PLAYING}")

                report_lines.append(f"歌曲标题: {bridge.LATEST_TITLE}")

                report_lines.append(f"艺术家/歌手: {bridge.LATEST_ARTIST}")

                report_lines.append(f"专辑名: {bridge.LATEST_ALBUM}")

                report_lines.append(f"总时长: {bridge.LATEST_DURATION} ms")

                report_lines.append(f"进度位置: {bridge.LATEST_POSITION} ms")

                report_lines.append(f"歌曲封面: {bridge.LATEST_COVER_URL[:100]}... (总字符: {len(bridge.LATEST_COVER_URL)})" if bridge.LATEST_COVER_URL else "无封面")

                report_lines.append(f"逐字歌词存在: {bool(bridge.LATEST_YRC)} (行数: {len(bridge.LATEST_YRC.splitlines()) if bridge.LATEST_YRC else 0})")

                report_lines.append(f"普通歌词存在: {bool(bridge.LATEST_LRC)} (行数: {len(bridge.LATEST_LRC.splitlines()) if bridge.LATEST_LRC else 0})")

                report_lines.append(f"翻译歌词存在: {bool(bridge.LATEST_TLYRIC)} (行数: {len(bridge.LATEST_TLYRIC.splitlines()) if bridge.LATEST_TLYRIC else 0})")

            except Exception as e_m:

                report_lines.append(f"媒体元数据诊断异常: {e_m}")

            # 5. 用户当前完整设置包 Dump

            report_lines.append("\n【5. 完整设置参数快照】")

            try:

                report_lines.append(json.dumps(bridge.LATEST_SETTINGS, ensure_ascii=False, indent=2))

            except Exception:

                pass

            report_lines.append("\n" + "=" * 70)

            report_lines.append("诊断结束")

            with open(log_path, "w", encoding="utf-8") as wf:

                wf.write("\n".join(report_lines))

            return {"ok": True, "path": log_path}

        except Exception as e:

            return {"ok": False, "error": str(e)}

    def clear_log_file(self) -> dict:

        """清空日志缓存"""

        return {"ok": True}

    def __init__(self):

        self._win = None

        self._is_fullscreen = False

    def bind_window(self, win):

        self._win = win

    def get_system_theme_info(self) -> dict:

        return bridge.read_windows_theme_and_accent()

    def get_system_gpus_info(self) -> dict:

        return SYSTEM_GPUS_DATA

    def get_custom_default_cover(self) -> str:

        """检查 thefen_assets 或根目录是否放有用户绘制的 default_cover.png，若有则返回 Base64 DataURL"""

        p = get_resource_path("default_cover.png")

        if os.path.isfile(p):

            try:

                with open(p, "rb") as f:

                    b64 = base64.b64encode(f.read()).decode("ascii")

                return f"data:image/png;base64,{b64}"

            except Exception:

                pass

        return ""

    def get_system_volume(self) -> float:

        return bridge.get_system_master_volume()

    def set_system_volume(self, level: float) -> bool:

        return bridge.set_system_master_volume(level)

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
        self._hwnd = user32.FindWindowW(None, "Aura Prism")
        return self._hwnd

    def is_window_fullscreen(self) -> bool:
        try:
            hwnd = self._get_hwnd()
            return bool(self._is_fullscreen or is_window_fullscreen(hwnd))
        except Exception:
            return bool(self._is_fullscreen)

    def toggle_fullscreen(self):
        if not self._win:
            return False
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return False
            GWL_STYLE = -16
            if not self._is_fullscreen:
                self._was_max_before_fs = bool(user32.IsZoomed(hwnd))
                if not self._was_max_before_fs:
                    save_player_window_geometry(hwnd)
                    rc = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                        self._pre_fs_rect = (rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top)
                        self._normal_bounds = self._pre_fs_rect
                self._is_fullscreen = True
                if self._was_max_before_fs:
                    user32.ShowWindow(hwnd, 9)
                hmon = user32.MonitorFromWindow(hwnd, 2)
                if hmon:
                    mi = MONITORINFO_LOCAL()
                    mi.cbSize = ctypes.sizeof(MONITORINFO_LOCAL)
                    if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                        mx = mi.rcMonitor.left
                        my = mi.rcMonitor.top
                        mw = mi.rcMonitor.right - mi.rcMonitor.left
                        mh = mi.rcMonitor.bottom - mi.rcMonitor.top
                        if dwmapi:
                            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(1)), 4)
                        user32.SetWindowPos(hwnd, 0, mx, my, mw, mh, 0x0004 | 0x0020 | 0x0040)
            else:
                self._is_fullscreen = False
                if dwmapi:
                    dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4)
                pre_rc = getattr(self, "_pre_fs_rect", None) or getattr(self, "_normal_bounds", None)
                if pre_rc and len(pre_rc) == 4:
                    rx, ry, rw, rh = pre_rc
                    user32.SetWindowPos(hwnd, 0, int(rx), int(ry), max(580, int(rw)), max(520, int(rh)), 0x0004 | 0x0020 | 0x0040)
                if getattr(self, "_was_max_before_fs", False):
                    user32.ShowWindow(hwnd, 3)
            record_player_window_state(hwnd)
            try:
                js_val = "true" if self._is_fullscreen else "false"
                self._win.evaluate_js(f"window.__onFullscreenChanged && window.__onFullscreenChanged({js_val})")
            except Exception:
                pass
        except Exception:
            pass
        return True

    def open_settings_window(self):
        launch_settings_process()
        return True

    def minimize_window(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd:
                user32.ShowWindow(hwnd, 6)
            elif self._win:
                self._win.minimize()
        except Exception:
            pass
        return True

    def toggle_maximize_window(self):
        try:
            if self._is_fullscreen:
                return self.toggle_fullscreen()
            hwnd = self._get_hwnd()
            if hwnd:
                if user32.IsZoomed(hwnd):
                    user32.ShowWindow(hwnd, 9)
                    record_player_window_state(hwnd)
                    return False
                else:
                    rc = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                        w = rc.right - rc.left
                        h = rc.bottom - rc.top
                        if w >= 580 and h >= 520:
                            self._normal_bounds = (rc.left, rc.top, w, h)
                    save_player_window_geometry(hwnd)
                    user32.ShowWindow(hwnd, 3)
                    record_player_window_state(hwnd)
                    return True
            elif self._win:
                self._win.maximize()
                return True
        except Exception:
            pass
        return False

    def is_window_maximized(self) -> bool:
        try:
            hwnd = self._get_hwnd()
            if hwnd:
                return bool(user32.IsZoomed(hwnd))
        except Exception:
            pass
        return False

    def is_maximized(self) -> bool:
        return self.is_window_maximized()

    def restore_window(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd and user32.IsWindow(hwnd) and user32.IsZoomed(hwnd):
                return self.toggle_maximize_window()
        except Exception:
            pass
        return False

    def maximize_window(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd and user32.IsWindow(hwnd) and not user32.IsZoomed(hwnd):
                return self.toggle_maximize_window()
        except Exception:
            pass
        return True

    def start_move(self):
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return
            if user32.IsZoomed(hwnd):
                return
            user32.ReleaseCapture()
            user32.SendMessageW(hwnd, 0x0112, 0xF010, 0)
        except Exception:
            pass

    def move_window_by(self, dx: int, dy: int):
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd) or user32.IsZoomed(hwnd):
                return False
            rc = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                return False
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            user32.SetWindowPos(hwnd, 0, rc.left + int(dx), rc.top + int(dy), 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
            return True
        except Exception:
            return False

    def finish_window_move(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd and user32.IsWindow(hwnd) and not user32.IsZoomed(hwnd):
                record_player_window_state(hwnd)
        except Exception:
            pass

    def close_window(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd:
                record_player_window_state(hwnd)
            action = bridge.LATEST_SETTINGS.get("closeWindowAction", "minimize")
            if action == "minimize":
                if self._win:
                    self._win.hide()
                elif hwnd:
                    user32.ShowWindow(hwnd, 0)
            else:
                if self._win:
                    self._win.destroy()
                elif hwnd:
                    user32.PostMessageW(hwnd, 0x0010, 0, 0)
        except Exception:
            pass
        return True

    def start_drag(self):
        """Windows 系统原生窗口平滑拖拽，支持最大化按住拖拽自动脱离还原并跟随光标"""
        try:
            if self._is_fullscreen:
                return False
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return False
            def _do_drag():
                try:
                    VK_LBUTTON = 0x01
                    if not (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        return
                    is_currently_max = bool(user32.IsZoomed(hwnd))
                    native_form = getattr(self._win, "native", None) if self._win else None
                    pt0 = POINT2()
                    user32.GetCursorPos(ctypes.byref(pt0))

                    if is_currently_max:
                        rc_cur = RECT()
                        user32.GetWindowRect(hwnd, ctypes.byref(rc_cur))
                        max_w = max(1, rc_cur.right - rc_cur.left)
                        ratio_x = max(0.12, min(0.88, (pt0.x - rc_cur.left) / max_w))

                        win_w, win_h = 960, 640
                        if hasattr(self, "_normal_bounds") and self._normal_bounds:
                            _, _, win_w, win_h = self._normal_bounds
                        win_w = max(580, int(win_w))
                        win_h = max(520, int(win_h))

                        new_left = int(pt0.x - win_w * ratio_x)
                        new_top = int(max(0, pt0.y - 18))

                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.SetWindowPos(hwnd, 0, new_left, new_top, win_w, win_h, 0x0004 | 0x0020)
                        record_player_window_state(hwnd)

                        def _notify_js():
                            try:
                                time.sleep(0.04)
                                if self._win:
                                    self._win.evaluate_js("window.__onWindowMaximizedChanged && window.__onWindowMaximizedChanged(false);")
                            except Exception:
                                pass
                        threading.Thread(target=_notify_js, daemon=True).start()

                    def _os_move():
                        cur_tid = kernel32.GetCurrentThreadId()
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
                        except Exception:
                            _os_move()
                    else:
                        _os_move()
                    rc_end = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc_end)):
                        w = rc_end.right - rc_end.left
                        h = rc_end.bottom - rc_end.top
                        if w >= 580 and h >= 520 and not user32.IsZoomed(hwnd) and not self._is_fullscreen:
                            self._normal_bounds = (rc_end.left, rc_end.top, w, h)
                            save_player_window_geometry(hwnd)
                except Exception:
                    pass
            threading.Thread(target=_do_drag, daemon=True).start()
        except Exception:
            pass
        return True

    def start_resize(self, direction: str):
        """Windows 系统原生 8 向边缘平滑拖拽调整窗口大小"""
        try:
            if self._is_fullscreen:
                return False
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd) or user32.IsZoomed(hwnd):
                return False
            dir_norm = str(direction).strip().lower()
            def _do_resize():
                try:
                    VK_LBUTTON = 0x01
                    if not (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        return
                    pt0 = POINT2()
                    if not user32.GetCursorPos(ctypes.byref(pt0)):
                        return
                    rc0 = RECT()
                    if not user32.GetWindowRect(hwnd, ctypes.byref(rc0)):
                        return
                    start_x = rc0.left
                    start_y = rc0.top
                    start_w = rc0.right - rc0.left
                    start_h = rc0.bottom - rc0.top
                    min_w, min_h = 580, 520
                    native_form = getattr(self._win, "native", None) if self._win else None
                    cur_w, cur_h = start_w, start_h
                    cur_x, cur_y = start_x, start_y
                    while (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        pt = POINT2()
                        if user32.GetCursorPos(ctypes.byref(pt)):
                            dx = pt.x - pt0.x
                            dy = pt.y - pt0.y
                            nx, ny, nw, nh = start_x, start_y, start_w, start_h
                            if "right" in dir_norm:
                                nw = max(min_w, start_w + dx)
                            elif "left" in dir_norm:
                                nw = max(min_w, start_w - dx)
                                nx = start_x + (start_w - nw)
                            if "bottom" in dir_norm:
                                nh = max(min_h, start_h + dy)
                            elif "top" in dir_norm:
                                nh = max(min_h, start_h - dy)
                                ny = start_y + (start_h - nh)
                            if nw != cur_w or nh != cur_h or nx != cur_x or ny != cur_y:
                                cur_w, cur_h = nw, nh
                                cur_x, cur_y = nx, ny
                                user32.SetWindowPos(hwnd, 0, nx, ny, nw, nh, 0x0004 | 0x0010)
                                if native_form is not None:
                                    def _sync_wf():
                                        try:
                                            native_form.SetBounds(nx, ny, nw, nh)
                                        except Exception:
                                            pass
                                    try:
                                        import System
                                        if getattr(native_form, "InvokeRequired", False):
                                            native_form.BeginInvoke(System.Action(_sync_wf))
                                        else:
                                            _sync_wf()
                                    except Exception:
                                        _sync_wf()
                        time.sleep(0.008)
                    rc_end = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc_end)):
                        w = rc_end.right - rc_end.left
                        h = rc_end.bottom - rc_end.top
                        if w >= min_w and h >= min_h and not user32.IsZoomed(hwnd):
                            self._normal_bounds = (rc_end.left, rc_end.top, w, h)
                            save_player_window_geometry(hwnd)
                except Exception:
                    pass
            threading.Thread(target=_do_resize, daemon=True).start()
        except Exception:
            pass
        return True

    def show_snap_layouts(self, btn_rect: dict = None):
        """鼠标悬停最大化按钮时调出 Windows 11 原生贴靠布局菜单 (Snap Layouts) 并定位在当前窗口按钮下方"""
        try:
            if self._is_fullscreen:
                return False
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return False
            fg_hwnd = user32.GetForegroundWindow()
            if fg_hwnd != hwnd:
                cur_tid = kernel32.GetCurrentThreadId()
                fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
                attached = False
                if fg_tid and fg_tid != cur_tid:
                    attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    if attached:
                        user32.AttachThreadInput(fg_tid, cur_tid, False)
                time.sleep(0.02)
            VK_LWIN = 0x5B
            VK_Z = 0x5A
            KEYEVENTF_KEYUP = 0x0002
            user32.keybd_event(VK_LWIN, 0, 0, 0)
            user32.keybd_event(VK_Z, 0, 0, 0)
            user32.keybd_event(VK_Z, 0, KEYEVENTF_KEYUP, 0)
            user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)

            def _reposition_snap():
                try:
                    dpi = 96
                    if hasattr(user32, "GetDpiForWindow"):
                        dpi = user32.GetDpiForWindow(hwnd) or 96
                    scale = dpi / 96.0

                    win_rc = wintypes.RECT()
                    if not user32.GetWindowRect(hwnd, ctypes.byref(win_rc)):
                        return

                    btn_bottom_screen = win_rc.top + int(round(44 * scale))
                    btn_right_screen = win_rc.right - int(round(42 * scale))
                    if isinstance(btn_rect, dict):
                        if "bottom" in btn_rect and btn_rect["bottom"] > 0:
                            btn_bottom_screen = win_rc.top + int(round(btn_rect["bottom"] * scale))
                        if "right" in btn_rect and btn_rect["right"] > 0:
                            btn_right_screen = win_rc.left + int(round(btn_rect["right"] * scale))

                    target_y = btn_bottom_screen + int(round(2 * scale))

                    user32.SetWindowPos.argtypes = [
                        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
                    ]
                    user32.SetWindowPos.restype = wintypes.BOOL

                    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
                    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
                    user32.EnumWindows.restype = wintypes.BOOL

                    start_t = time.time()
                    while time.time() - start_t < 1.4:
                        time.sleep(0.015)
                        if not user32.GetWindowRect(hwnd, ctypes.byref(win_rc)):
                            continue

                        cur_target_y = target_y

                        def enum_cb(h, lp):
                            if user32.IsWindowVisible(h):
                                rc = wintypes.RECT()
                                user32.GetWindowRect(h, ctypes.byref(rc))
                                fw = rc.right - rc.left
                                fh = rc.bottom - rc.top
                                if 50 <= fw <= 1600 and 50 <= fh <= 1200:
                                    buf = ctypes.create_unicode_buffer(256)
                                    user32.GetClassNameW(h, buf, 256)
                                    cname = buf.value.lower()
                                    if any(k in cname for k in (
                                        "xaml_windowedpopupclass", "popup", "xamlexplorerhostislandwindow",
                                        "snapflyout", "shell_flyout", "islandwindow", "flyout",
                                        "windows.ui.core.corewindow", "toplevelwindowforoverflowxamlisland",
                                        "windows.ui", "shell"
                                    )) and h != hwnd:
                                        target_x = btn_right_screen - fw + int(round(4 * scale))
                                        hmon = user32.MonitorFromWindow(hwnd, 2)
                                        if hmon:
                                            mi = MONITORINFO_LOCAL()
                                            mi.cbSize = ctypes.sizeof(MONITORINFO_LOCAL)
                                            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                                                target_x = max(mi.rcWork.left + 8, min(mi.rcWork.right - fw - 8, target_x))
                                                final_y = max(mi.rcWork.top + 4, min(mi.rcWork.bottom - fh - 8, cur_target_y))
                                            else:
                                                final_y = cur_target_y
                                        else:
                                            final_y = cur_target_y
                                        if abs(rc.left - target_x) > 2 or abs(rc.top - final_y) > 2:
                                            user32.SetWindowPos(h, 0, int(target_x), int(final_y), 0, 0, 0x0001 | 0x0004 | 0x0010 | 0x4000)
                            return 1
                        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
                except Exception:
                    pass
            threading.Thread(target=_reposition_snap, daemon=True).start()
        except Exception:
            pass
        return True

    def send_media_command(self, cmd_json: str):

        return bridge.send_smtc_command(cmd_json)

    def load_config(self) -> dict:

        if os.path.exists(CONFIG_FILE):

            try:

                with open(CONFIG_FILE, "r", encoding="utf-8") as f:

                    cfg = json.load(f)

                s = {**bridge.FACTORY_DEFAULT_SETTINGS, **cfg.get("settings", cfg)}

                cfg["settings"] = s

                return cfg

            except Exception:

                pass

        return {"version": 10, "lyricOffsetMs": 0, "settings": dict(bridge.FACTORY_DEFAULT_SETTINGS)}

    def broadcast_settings_update(self, config_json: str, offset_ms: int = 0):

        try:

            obj = json.loads(config_json) if isinstance(config_json, str) else config_json

            s = {**bridge.FACTORY_DEFAULT_SETTINGS, **obj.get("settings", obj)}

            bridge.LATEST_SETTINGS = s

            bridge.LATEST_OFFSET_MS = offset_ms

            persist_player_config({"version": 10, "lyricOffsetMs": offset_ms, "settings": s})

            bridge.broadcast_ws_event({

                "type": "settings_sync",

                "settings": s,

                "lyricOffsetMs": offset_ms,

                "themeRgb": bridge.LATEST_THEME_RGB

            })

            _sync_child_workers_async(bool(s.get("dtEnabled")), bool(s.get("tbEnabled")), bool(s.get("capsuleEnabled")))

            return True

        except Exception:

            return False

    def copy_image_to_clipboard(self, data_url: str) -> dict:

        try:

            if not data_url or "," not in data_url:

                return {"ok": False}

            b64_data = data_url.split(",", 1)[1]

            raw_bytes = base64.b64decode(b64_data)

            temp_img = os.path.join(APP_DATA_DIR, "clipboard_cover_tmp.png")

            with open(temp_img, "wb") as wf:

                wf.write(raw_bytes)

            ps = f"Add-Type -AssemblyName System.Windows.Forms, System.Drawing; [System.Windows.Forms.Clipboard]::SetImage([System.Drawing.Image]::FromFile('{temp_img}'))"

            enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")

            subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc], capture_output=True, creationflags=0x08000000)

            return {"ok": True}

        except Exception as e:

            return {"ok": False, "error": str(e)}

    def save_cover_image(self, folder_path: str, filename: str, data_url: str) -> dict:

        try:

            if not data_url or "," not in data_url:

                return {"ok": False}

            target_dir = resolve_target_save_dir(folder_path)

            safe_name = re.sub(r'[\\/:*?"<>|]', "_", filename or "cover.png")

            out_path = os.path.join(target_dir, safe_name)

            b64_data = data_url.split(",", 1)[1]

            with open(out_path, "wb") as wf:

                wf.write(base64.b64decode(b64_data))

            return {"ok": True, "path": out_path}

        except Exception as e:

            return {"ok": False, "error": str(e)}

# ================= 落地式 C# WinUI 3 托盘菜单渲染器 (彻底消除左侧图标白条与原生浅色悬停框) =================

_TRAY_RENDERER_CLASS = None

_TRAY_COMPILE_TRIED = False

def get_csharp_tray_renderer_class():

    global _TRAY_RENDERER_CLASS, _TRAY_COMPILE_TRIED

    if _TRAY_RENDERER_CLASS is not None:

        return _TRAY_RENDERER_CLASS

    if _TRAY_COMPILE_TRIED:

        return None

    _TRAY_COMPILE_TRIED = True

    try:

        import clr

        import System

        from Microsoft.CSharp import CSharpCodeProvider

        from System.CodeDom.Compiler import CompilerParameters

        dll_path = os.path.join(APP_DATA_DIR, "ThefenTrayRenderer_v12.dll")

        if not os.path.exists(dll_path):

            rt_dir = System.Runtime.InteropServices.RuntimeEnvironment.GetRuntimeDirectory()

            code = r"""

            using System;

            using System.Drawing;

            using System.Drawing.Drawing2D;

            using System.Windows.Forms;

            namespace ThefenTrayRendererNs {

                public class WinUI3ColorTable : ProfessionalColorTable {

                    private Color _bg;

                    private Color _bd;

                    public WinUI3ColorTable(bool isDark) {

                        this.UseSystemColors = false;

                        _bg = isDark ? Color.FromArgb(32, 32, 38) : Color.FromArgb(248, 248, 252);

                        _bd = isDark ? Color.FromArgb(68, 68, 78) : Color.FromArgb(214, 214, 224);

                    }

                    public override Color ToolStripDropDownBackground { get { return _bg; } }

                    public override Color ImageMarginGradientBegin { get { return _bg; } }

                    public override Color ImageMarginGradientMiddle { get { return _bg; } }

                    public override Color ImageMarginGradientEnd { get { return _bg; } }

                    public override Color MenuBorder { get { return _bd; } }

                    public override Color MenuItemBorder { get { return Color.Transparent; } }

                    public override Color MenuItemSelected { get { return Color.Transparent; } }

                    public override Color CheckBackground { get { return _bg; } }

                    public override Color CheckSelectedBackground { get { return _bg; } }

                }

                public class WinUI3TrayMenuRenderer : ToolStripProfessionalRenderer {

                    private bool _dark;

                    private Color _bg;

                    public WinUI3TrayMenuRenderer(bool isDark) : base(new WinUI3ColorTable(isDark)) {

                        _dark = isDark;

                        _bg = isDark ? Color.FromArgb(32, 32, 38) : Color.FromArgb(248, 248, 252);

                        this.RoundedEdges = false;

                    }

                    protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e) {

                        using (SolidBrush br = new SolidBrush(_bg)) {

                            e.Graphics.FillRectangle(br, e.ToolStrip.ClientRectangle);

                            e.Graphics.FillRectangle(br, e.AffectedBounds);

                        }

                    }

                    protected override void OnRenderImageMargin(ToolStripRenderEventArgs e) {

                        using (SolidBrush br = new SolidBrush(_bg)) {

                            e.Graphics.FillRectangle(br, e.AffectedBounds);

                        }

                    }

                    protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e) {

                        Color bd = _dark ? Color.FromArgb(68, 68, 78) : Color.FromArgb(214, 214, 224);

                        using (Pen p = new Pen(bd, 1f)) {

                            Rectangle r = new Rectangle(0, 0, e.ToolStrip.Width - 1, e.ToolStrip.Height - 1);

                            e.Graphics.DrawRectangle(p, r);

                        }

                    }

                    protected override void OnRenderMenuItemBackground(ToolStripItemRenderEventArgs e) {

                        using (SolidBrush bgBr = new SolidBrush(_bg)) {

                            e.Graphics.FillRectangle(bgBr, new Rectangle(0, 0, e.Item.Width, e.Item.Height));

                        }

                        if (!e.Item.Selected) return;

                        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;

                        Rectangle rc = new Rectangle(4, 2, e.Item.Width - 8, e.Item.Height - 4);

                        Color hoverBg = _dark ? Color.FromArgb(64, 64, 76) : Color.FromArgb(228, 228, 238);

                        using (GraphicsPath path = CreateRoundRect(rc, 6))

                        using (SolidBrush br = new SolidBrush(hoverBg)) {

                            e.Graphics.FillPath(br, path);

                        }

                    }

                    protected override void OnRenderItemImage(ToolStripItemImageRenderEventArgs e) {

                        if (e.Image != null) {

                            e.Graphics.InterpolationMode = InterpolationMode.HighQualityBicubic;

                            e.Graphics.DrawImage(e.Image, e.ImageRectangle);

                        }

                    }

                    protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e) {

                        e.TextColor = _dark ? Color.FromArgb(245, 245, 250) : Color.FromArgb(24, 24, 30);

                        base.OnRenderItemText(e);

                    }

                    protected override void OnRenderSeparator(ToolStripSeparatorRenderEventArgs e) {

                        using (SolidBrush bgBr = new SolidBrush(_bg)) {

                            e.Graphics.FillRectangle(bgBr, new Rectangle(0, 0, e.Item.Width, e.Item.Height));

                        }

                        Color sep = _dark ? Color.FromArgb(62, 62, 72) : Color.FromArgb(222, 222, 230);

                        int y = e.Item.Height / 2;

                        using (Pen p = new Pen(sep, 1f)) {

                            e.Graphics.DrawLine(p, 10, y, e.Item.Width - 10, y);

                        }

                    }

                    private static GraphicsPath CreateRoundRect(Rectangle r, int radius) {

                        GraphicsPath path = new GraphicsPath();

                        int d = radius * 2;

                        path.AddArc(r.X, r.Y, d, d, 180, 90);

                        path.AddArc(r.Right - d, r.Y, d, d, 270, 90);

                        path.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90);

                        path.AddArc(r.X, r.Bottom - d, d, d, 90, 90);

                        path.CloseFigure();

                        return path;

                    }

                    public static void Apply(ContextMenuStrip menu, bool isDark) {

                        menu.Renderer = new WinUI3TrayMenuRenderer(isDark);

                    }

                }

            }

            """

            provider = CSharpCodeProvider()

            cp = CompilerParameters()

            cp.GenerateInMemory = False

            cp.OutputAssembly = dll_path

            cp.ReferencedAssemblies.Add(os.path.join(rt_dir, "System.dll"))

            cp.ReferencedAssemblies.Add(os.path.join(rt_dir, "System.Drawing.dll"))

            cp.ReferencedAssemblies.Add(os.path.join(rt_dir, "System.Windows.Forms.dll"))

            res = provider.CompileAssemblyFromSource(cp, code)

            if res.Errors.HasErrors:

                return None

        clr.AddReference(dll_path)

        from ThefenTrayRendererNs import WinUI3TrayMenuRenderer

        _TRAY_RENDERER_CLASS = WinUI3TrayMenuRenderer

    except Exception as e:

        bridge.log_bridge(f"加载托盘菜单渲染器异常: {e}")

    return _TRAY_RENDERER_CLASS

def start_winui3_system_tray(api: PlayerHostAPI):

    def _tray_thread():

        global _TRAY_SYNC_CALLBACK

        try:

            import clr

            clr.AddReference("System.Drawing")

            clr.AddReference("System.Windows.Forms")

            import System

            import System.Drawing

            import System.Drawing.Drawing2D

            import System.Windows.Forms

            def create_custom_app_icon():

                bmp = System.Drawing.Bitmap(64, 64)

                g = System.Drawing.Graphics.FromImage(bmp)

                g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias

                br_bg = System.Drawing.SolidBrush(System.Drawing.Color.FromArgb(255, 34, 139, 230))

                g.FillEllipse(br_bg, 4, 4, 56, 56)

                pen_w = System.Drawing.Pen(System.Drawing.Color.White, 4.2)

                pen_w.StartCap = System.Drawing.Drawing2D.LineCap.Round

                pen_w.EndCap = System.Drawing.Drawing2D.LineCap.Round

                g.DrawLine(pen_w, 26, 42, 26, 18)

                g.DrawLine(pen_w, 26, 18, 44, 14)

                g.DrawLine(pen_w, 44, 14, 44, 38)

                br_w = System.Drawing.SolidBrush(System.Drawing.Color.White)

                g.FillEllipse(br_w, 16, 36, 13, 11)

                g.FillEllipse(br_w, 34, 32, 13, 11)

                pen_w.Dispose()

                br_w.Dispose()

                br_bg.Dispose()

                g.Dispose()

                return System.Drawing.Icon.FromHandle(bmp.GetHicon())

            def draw_fluent_icon(kind: str, is_dark: bool):

                bmp = System.Drawing.Bitmap(20, 20)

                g = System.Drawing.Graphics.FromImage(bmp)

                g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias

                col = System.Drawing.Color.FromArgb(240, 240, 245) if is_dark else System.Drawing.Color.FromArgb(32, 32, 38)

                pen = System.Drawing.Pen(col, 1.5)

                pen.StartCap = System.Drawing.Drawing2D.LineCap.Round

                pen.EndCap = System.Drawing.Drawing2D.LineCap.Round

                brush = System.Drawing.SolidBrush(col)

                if kind == "window":

                    # Win11 主窗口图标：圆角外框 + 顶部标题栏 + 居中音符

                    g.DrawRectangle(pen, 2, 2, 15, 15)

                    g.DrawLine(pen, 2, 6, 17, 6)

                    g.FillEllipse(brush, 8, 10, 3, 3)

                    g.DrawLine(pen, 11, 8, 11, 11)

                elif kind == "desktop":

                    # Win11 桌面显示器图标：带圆角底座

                    g.DrawRectangle(pen, 2, 2, 15, 11)

                    g.DrawLine(pen, 7, 17, 12, 17)

                    g.DrawLine(pen, 9.5, 13, 9.5, 17)

                elif kind == "taskbar":

                    # Win11 任务栏图标：底部任务栏长条 + 居中歌词指示点

                    g.DrawRectangle(pen, 2, 3, 15, 13)

                    g.DrawLine(pen, 2, 12, 17, 12)

                    g.FillRectangle(brush, 5, 14, 3, 1)

                    g.FillRectangle(brush, 10, 14, 4, 1)

                elif kind == "capsule":

                    # Win11 迷你控件（灵动胶囊）图标：圆角胶囊框 + 左侧圆形曲绘位 + 右侧双横线

                    g.DrawRectangle(pen, 2, 5, 15, 9)

                    g.FillEllipse(brush, 4, 7, 5, 5)

                    g.DrawLine(pen, 11, 8, 15, 8)

                    g.DrawLine(pen, 11, 11, 14, 11)

                elif kind == "recap":

                    # Win11 今日听歌统计图标：三根统计柱状图 + 底部基准线

                    g.DrawLine(pen, 3, 16, 16, 16)

                    g.FillRectangle(brush, 4, 10, 2.5, 6)

                    g.FillRectangle(brush, 8.5, 5, 2.5, 11)

                    g.FillRectangle(brush, 13, 8, 2.5, 8)

                elif kind == "settings":

                    # Win11 标准八齿圆角齿轮（绝非十字准星）

                    center_x, center_y = 9.5, 9.5

                    g.DrawEllipse(pen, 6, 6, 7, 7)

                    # 绘制 8 个齿牙

                    teeth = [

                        (9.5, 2, 9.5, 4.5), (9.5, 14.5, 9.5, 17),

                        (2, 9.5, 4.5, 9.5), (14.5, 9.5, 17, 9.5),

                        (4.2, 4.2, 6, 6), (13, 13, 14.8, 14.8),

                        (4.2, 14.8, 6, 13), (13, 6, 14.8, 4.2)

                    ]

                    for x1, y1, x2, y2 in teeth:

                        g.DrawLine(pen, float(x1), float(y1), float(x2), float(y2))

                elif kind == "exit":

                    # Win11 流线型退出图标：向右箭头 + 门框

                    g.DrawLine(pen, 9, 3, 3, 3)

                    g.DrawLine(pen, 3, 3, 3, 16)

                    g.DrawLine(pen, 3, 16, 9, 16)

                    g.DrawLine(pen, 7, 9.5, 16, 9.5)

                    g.DrawLine(pen, 13, 6.5, 16, 9.5)

                    g.DrawLine(pen, 13, 12.5, 16, 9.5)

                brush.Dispose()

                pen.Dispose()

                g.Dispose()

                return bmp

            notify_icon = System.Windows.Forms.NotifyIcon()

            notify_icon.Text = "Aura Prism"

            ico_path = get_resource_path("app.ico")

            if os.path.isfile(ico_path):

                try:

                    notify_icon.Icon = System.Drawing.Icon(ico_path)

                except Exception:

                    notify_icon.Icon = create_custom_app_icon()

            else:

                notify_icon.Icon = create_custom_app_icon()

            notify_icon.Visible = True

            menu = System.Windows.Forms.ContextMenuStrip()

            menu.ShowImageMargin = True

            try:

                menu.Font = System.Drawing.Font("Segoe UI Variable Text", 9.5)

            except Exception:

                menu.Font = System.Drawing.Font("Microsoft YaHei UI", 9.0)

            menu.Padding = System.Windows.Forms.Padding(6, 6, 6, 6)

            item_main = System.Windows.Forms.ToolStripMenuItem("显示 Aura Prism")

            item_dt = System.Windows.Forms.ToolStripMenuItem("开启桌面歌词")

            item_tb = System.Windows.Forms.ToolStripMenuItem("开启任务栏歌词")

            item_cap = System.Windows.Forms.ToolStripMenuItem("开启迷你播放器")

            item_recap = System.Windows.Forms.ToolStripMenuItem("听歌统计")

            item_settings = System.Windows.Forms.ToolStripMenuItem("打开设置面板")

            item_exit = System.Windows.Forms.ToolStripMenuItem("退出程序")

            all_items = (item_main, item_dt, item_tb, item_cap, item_recap, item_settings, item_exit)

            for it in all_items:

                it.Padding = System.Windows.Forms.Padding(6, 5, 12, 5)

            menu.Items.Add(item_main)

            menu.Items.Add(System.Windows.Forms.ToolStripSeparator())

            menu.Items.Add(item_dt)

            menu.Items.Add(item_tb)

            menu.Items.Add(item_cap)

            menu.Items.Add(System.Windows.Forms.ToolStripSeparator())

            menu.Items.Add(item_recap)

            menu.Items.Add(item_settings)

            menu.Items.Add(System.Windows.Forms.ToolStripSeparator())

            menu.Items.Add(item_exit)

            renderer_cls = get_csharp_tray_renderer_class()

            def sync_menu_appearance_and_labels(*args):

                try:

                    s = bridge.LATEST_SETTINGS

                    theme_pref = s.get("settingsTheme", "dark")

                    is_dark = True

                    if theme_pref == "light":

                        is_dark = False

                    elif theme_pref == "system":

                        try:

                            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:

                                v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")

                                is_dark = (int(v) == 0)

                        except Exception:

                            is_dark = True

                    bg_col = System.Drawing.Color.FromArgb(32, 32, 38) if is_dark else System.Drawing.Color.FromArgb(248, 248, 252)

                    fg_col = System.Drawing.Color.FromArgb(245, 245, 250) if is_dark else System.Drawing.Color.FromArgb(24, 24, 30)

                    menu.BackColor = bg_col

                    if renderer_cls is not None:

                        renderer_cls.Apply(menu, bool(is_dark))

                    for it in all_items:

                        it.ForeColor = fg_col

                        it.BackColor = bg_col

                    item_main.Image = draw_fluent_icon("window", is_dark)

                    item_dt.Image = draw_fluent_icon("desktop", is_dark)

                    item_tb.Image = draw_fluent_icon("taskbar", is_dark)

                    item_cap.Image = draw_fluent_icon("capsule", is_dark)

                    item_recap.Image = draw_fluent_icon("recap", is_dark)

                    item_settings.Image = draw_fluent_icon("settings", is_dark)

                    item_exit.Image = draw_fluent_icon("exit", is_dark)

                    dt_on = bool(s.get("dtEnabled", False))

                    tb_on = bool(s.get("tbEnabled", False))

                    cap_on = bool(s.get("capsuleEnabled", False))

                    item_dt.Text = "关闭桌面歌词" if dt_on else "开启桌面歌词"

                    item_tb.Text = "关闭任务栏歌词" if tb_on else "开启任务栏歌词"

                    item_cap.Text = "关闭迷你播放器" if cap_on else "开启迷你播放器"

                    if dwmapi and menu.Handle != System.IntPtr.Zero:

                        h_menu = int(menu.Handle.ToInt64()) if hasattr(menu.Handle, "ToInt64") else int(menu.Handle.ToInt32())

                        corner_round = ctypes.c_uint(2)

                        dwmapi.DwmSetWindowAttribute(h_menu, 33, ctypes.byref(corner_round), ctypes.sizeof(corner_round))

                except Exception:

                    pass

            menu.Opening += sync_menu_appearance_and_labels

            _TRAY_SYNC_CALLBACK = lambda: menu.BeginInvoke(System.Windows.Forms.MethodInvoker(sync_menu_appearance_and_labels)) if getattr(menu, "InvokeRequired", False) else sync_menu_appearance_and_labels()

            def on_show_main(s, e):

                try:

                    if api._win:

                        api._win.show()

                        api._win.restore()

                except Exception:

                    pass

                hwnd = user32.FindWindowW(None, "Aura Prism")

                if hwnd:

                    user32.ShowWindow(hwnd, 5)  # SW_SHOW：重新在任务栏和桌面显示

                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE：还原窗口

                    user32.SetForegroundWindow(hwnd)

            def on_toggle_dt(s, e):
                new_val = not bool(bridge.LATEST_SETTINGS.get("dtEnabled", False))
                bridge.LATEST_SETTINGS["dtEnabled"] = new_val
                bridge.save_current_settings_to_file()
                api.broadcast_settings_update(json.dumps({"settings": bridge.LATEST_SETTINGS}), bridge.LATEST_OFFSET_MS)

            def on_toggle_tb(s, e):
                new_val = not bool(bridge.LATEST_SETTINGS.get("tbEnabled", False))
                bridge.LATEST_SETTINGS["tbEnabled"] = new_val
                bridge.save_current_settings_to_file()
                api.broadcast_settings_update(json.dumps({"settings": bridge.LATEST_SETTINGS}), bridge.LATEST_OFFSET_MS)

            def on_toggle_cap(s, e):
                new_val = not bool(bridge.LATEST_SETTINGS.get("capsuleEnabled", False))
                bridge.LATEST_SETTINGS["capsuleEnabled"] = new_val
                bridge.save_current_settings_to_file()
                api.broadcast_settings_update(json.dumps({"settings": bridge.LATEST_SETTINGS}), bridge.LATEST_OFFSET_MS)

            def on_open_recap(s, e):

                api.open_recap_window()

            def on_open_settings(s, e):

                launch_settings_process()

            def on_exit_app(s, e):
                notify_icon.Visible = False
                try:
                    hwnd = user32.FindWindowW(None, "Aura Prism")
                    if hwnd:
                        record_player_window_state(hwnd)
                except Exception:
                    pass
                try:
                    persist_player_config({
                        "version": 10,
                        "lyricOffsetMs": bridge.LATEST_OFFSET_MS,
                        "settings": bridge.LATEST_SETTINGS
                    })
                except Exception:
                    pass
                global SETTINGS_PROC, DESKTOP_PROC, TASKBAR_PROC, CAPSULE_PROC
                for p in (SETTINGS_PROC, DESKTOP_PROC, TASKBAR_PROC, CAPSULE_PROC):
                    if p and p.poll() is None:
                        try: p.terminate()
                        except Exception: pass
                os._exit(0)

            item_main.Click += on_show_main

            item_dt.Click += on_toggle_dt

            item_tb.Click += on_toggle_tb

            item_cap.Click += on_toggle_cap

            item_recap.Click += on_open_recap

            item_settings.Click += on_open_settings

            item_exit.Click += on_exit_app

            notify_icon.DoubleClick += on_show_main

            notify_icon.ContextMenuStrip = menu

            sync_menu_appearance_and_labels()

            System.Windows.Forms.Application.Run()

        except Exception as e:

            bridge.log_bridge(f"Tray 异常: {e}")

    threading.Thread(target=_tray_thread, daemon=True).start()

GLOBAL_PLAYER_API_INSTANCE = None

def handle_host_command(data: dict):

    act = data.get("action", "")

    if act == "host_open_settings":

        launch_settings_process()

    elif act == "host_open_recap":

        if GLOBAL_PLAYER_API_INSTANCE:

            GLOBAL_PLAYER_API_INSTANCE.open_recap_window()

    elif act == "host_restart_smtc":

        bridge.restart_smtc_worker()

    elif act == "host_apply_child_processes":

        s = data.get("settings", bridge.LATEST_SETTINGS)

        configure_windows_gpu_preference(bool(s.get("gpuAccelEnabled", True)), str(s.get("gpuDevice", "default")))

        _sync_child_workers_async(bool(s.get("dtEnabled")), bool(s.get("tbEnabled")), bool(s.get("capsuleEnabled")))

    elif act == "host_save_full_settings":

        s = data.get("settings", bridge.LATEST_SETTINGS)

        off_ms = data.get("lyricOffsetMs", bridge.LATEST_OFFSET_MS)

        configure_windows_gpu_preference(bool(s.get("gpuAccelEnabled", True)), str(s.get("gpuDevice", "default")))

        persist_player_config({"version": 10, "lyricOffsetMs": off_ms, "settings": s})

        _sync_child_workers_async(bool(s.get("dtEnabled")), bool(s.get("tbEnabled")), bool(s.get("capsuleEnabled")))

    elif act == "host_sync_child_field":

        key = data.get("key")

        val = data.get("value")

        if key:

            bridge.LATEST_SETTINGS[key] = val

            try:

                with open(CONFIG_FILE, "w", encoding="utf-8") as wf:

                    json.dump({"version": 10, "lyricOffsetMs": bridge.LATEST_OFFSET_MS, "settings": bridge.LATEST_SETTINGS}, wf, ensure_ascii=False, indent=2)

            except Exception:

                pass

            if key in ("dtEnabled", "tbEnabled", "capsuleEnabled"):

                _sync_child_workers_async(bool(bridge.LATEST_SETTINGS.get("dtEnabled")), bool(bridge.LATEST_SETTINGS.get("tbEnabled")), bool(bridge.LATEST_SETTINGS.get("capsuleEnabled")))

def register_thefentheme_association():
    """注册 .ap 与 .thefentheme 文件关联至当前应用，支持双击一键自动启动并导入"""
    try:
        import winreg
        exe_path = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(sys.argv[0])
        if getattr(sys, "frozen", False):
            open_cmd = f'"{exe_path}" "%1"'
            icon_path = f'"{exe_path}",0'
        else:
            open_cmd = f'"{sys.executable}" "{os.path.abspath(__file__)}" "%1"'
            app_ico = os.path.join(EXE_BASE_DIR, "app.ico")
            icon_path = f'"{app_ico}",0' if os.path.isfile(app_ico) else f'"{sys.executable}",0'

        # 1. 注册 .thefentheme
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.thefentheme") as k_ext:
            winreg.SetValueEx(k_ext, "", 0, winreg.REG_SZ, "AuraPrism.Theme")
        prog_key = r"Software\Classes\AuraPrism.Theme"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_key) as k_prog:
            winreg.SetValueEx(k_prog, "", 0, winreg.REG_SZ, "Aura Prism 主题配置文件")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_key + r"\DefaultIcon") as k_ico:
            winreg.SetValueEx(k_ico, "", 0, winreg.REG_SZ, icon_path)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_key + r"\shell\open\command") as k_cmd:
            winreg.SetValueEx(k_cmd, "", 0, winreg.REG_SZ, open_cmd)

        # 2. 注册 .ap 方案文件
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\.ap") as k_ap:
            winreg.SetValueEx(k_ap, "", 0, winreg.REG_SZ, "AuraPrism.ap")
        prog_ap = r"Software\Classes\AuraPrism.ap"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_ap) as k_prog_ap:
            winreg.SetValueEx(k_prog_ap, "", 0, winreg.REG_SZ, "Aura Prism 播放器配置方案")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_ap + r"\DefaultIcon") as k_ico:
            winreg.SetValueEx(k_ico, "", 0, winreg.REG_SZ, icon_path)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, prog_ap + r"\shell\open\command") as k_cmd:
            winreg.SetValueEx(k_cmd, "", 0, winreg.REG_SZ, open_cmd)

        # 3. FileExts
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.ap\OpenWithProgids") as k_owp:
            winreg.SetValueEx(k_owp, "AuraPrism.ap", 0, winreg.REG_NONE, b"")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.ap\OpenWithList") as k_owl:
            winreg.SetValueEx(k_owl, "a", 0, winreg.REG_SZ, "AuraPrism.exe")
            winreg.SetValueEx(k_owl, "MRUList", 0, winreg.REG_SZ, "a")

        # 4. Applications
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\AuraPrism.exe\shell\open\command") as k_app_cmd:
            winreg.SetValueEx(k_app_cmd, "", 0, winreg.REG_SZ, open_cmd)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\Applications\AuraPrism.exe\SupportedTypes") as k_app_types:
            winreg.SetValueEx(k_app_types, ".ap", 0, winreg.REG_SZ, "")
            winreg.SetValueEx(k_app_types, ".thefentheme", 0, winreg.REG_SZ, "")

        # 5. App Paths
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths\AuraPrism.exe") as k_path:
            winreg.SetValueEx(k_path, "", 0, winreg.REG_SZ, exe_path)
            winreg.SetValueEx(k_path, "Path", 0, winreg.REG_SZ, EXE_BASE_DIR)

        try:
            SHCNE_ASSOCCHANGED = 0x08000000
            SHCNF_IDLIST = 0
            shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
        except Exception:
            pass
    except Exception:
        pass

def get_passed_theme_arg() -> str:

    """提取命令行中传入的 .thefentheme 或 .json 配置文件路径"""

    for arg in sys.argv[1:]:

        if arg.startswith("-"):

            continue

        clean = arg.strip(" \"'")

        if clean.lower().endswith(".ap") or clean.lower().endswith(".thefentheme") or (clean.lower().endswith(".json") and os.path.isfile(clean)):

            if os.path.isfile(clean):

                return os.path.abspath(clean)

    return ""

def send_theme_import_to_running(file_path: str):

    """向已运行的播放器主进程发送导入主题指令"""

    import socket

    import struct

    try:

        s = socket.create_connection(("127.0.0.1", 38765), timeout=2.0)

        req = (

            "GET / HTTP/1.1\r\n"

            "Host: 127.0.0.1:38765\r\n"

            "Upgrade: websocket\r\n"

            "Connection: Upgrade\r\n"

            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"

            "Sec-WebSocket-Version: 13\r\n\r\n"

        )

        s.sendall(req.encode("utf-8"))

        resp = s.recv(1024)

        if b"101 Switching Protocols" in resp:

            payload = json.dumps({"type": "import_theme_file", "path": file_path}, ensure_ascii=False).encode("utf-8")

            payload_len = len(payload)

            mask_key = os.urandom(4)

            if payload_len < 126:

                header = bytes([0x81, 0x80 | payload_len]) + mask_key

            elif payload_len <= 0xFFFF:

                header = bytes([0x81, 0x80 | 126]) + struct.pack("!H", payload_len) + mask_key

            else:

                header = bytes([0x81, 0x80 | 127]) + struct.pack("!Q", payload_len) + mask_key

            masked = bytearray(payload_len)

            for i in range(payload_len):

                masked[i] = payload[i] ^ mask_key[i % 4]

            s.sendall(header + bytes(masked))

            time.sleep(0.3)

        s.close()

    except Exception:

        pass

def cleanup_stale_child_processes():
    """程序启动时，强力清理上次异常退出遗留的僵尸子进程与悬挂端口，杜绝快速重启卡顿"""
    stale_names = [
        "AuraPrismDesktopLyric.exe",
        "AuraPrismTaskbarLyric.exe",
        "AuraPrismCapsulePlayer.exe",
        "AuraPrismSettings.exe",
    ]
    for name in stale_names:
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", name],
                capture_output=True,
                creationflags=0x08000000,
                timeout=1.0
            )
        except Exception:
            pass

_GLOBAL_JOB_OBJECT = None
def init_process_job_object():
    """Windows Job Object：确保主进程无论以任何方式退出或被强制关闭，所有子进程均由操作系统内核级自动瞬间回收"""
    global _GLOBAL_JOB_OBJECT
    try:
        job = kernel32.CreateJobObjectW(None, None)
        if job:
            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
                    ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]
            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]
            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryLimit", ctypes.c_size_t),
                    ("PeakJobMemoryLimit", ctypes.c_size_t),
                ]
            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())
            _GLOBAL_JOB_OBJECT = job
    except Exception:
        pass

if __name__ == "__main__":

    if "--recap" in sys.argv:

        import recap_window

        recap_window.main()

        sys.exit(0)

    if "--capsule" in sys.argv:

        import capsule_window

        capsule_window.main()

        sys.exit(0)

    ERROR_ALREADY_EXISTS = 183

    _MAIN_MUTEX = kernel32.CreateMutexW(None, False, "AuraPrism_Master_Mutex_v10")

    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:

        passed_theme = get_passed_theme_arg()

        if passed_theme:

            send_theme_import_to_running(passed_theme)

        hwnd = user32.FindWindowW(None, "Aura Prism")

        if hwnd:
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
        os._exit(0)

    # 成功拿到主进程单例权，初始化进程 Job 树并清理遗留僵尸子进程
    init_process_job_object()
    cleanup_stale_child_processes()

    # 注册 .thefentheme 关联

    register_thefentheme_association()

    passed_theme = get_passed_theme_arg()

    INITIAL_THEME_IMPORT_RES = None

    if passed_theme:

        INITIAL_THEME_IMPORT_RES = bridge.apply_theme_file(passed_theme)

    bridge.register_host_command_handler(handle_host_command)

    api = PlayerHostAPI()

    GLOBAL_PLAYER_API_INSTANCE = api

    cfg = api.load_config()
    if not passed_theme:
        bridge.LATEST_SETTINGS = cfg.get("settings", dict(bridge.FACTORY_DEFAULT_SETTINGS))
        bridge.LATEST_OFFSET_MS = cfg.get("lyricOffsetMs", 0)

    # 启动时将 thefen_assets/default_cover.png 转为 Base64 注入全局设置，供任务栏与桌面子进程直接取用

    custom_default_b64 = api.get_custom_default_cover()

    if custom_default_b64:

        bridge.LATEST_SETTINGS["_customDefaultCoverB64"] = custom_default_b64

    bridge.SYSTEM_GPUS_DATA = SYSTEM_GPUS_DATA

    threading.Thread(target=lambda: asyncio.run(bridge.main()), daemon=True).start()

    start_winui3_system_tray(api)

    sys_theme = bridge.read_windows_theme_and_accent()

    acc_hex = sys_theme.get("accentHex", "#52b7e8")

    html_url = get_resource_path("index.html") + f"?accent={acc_hex.lstrip('#')}"

    saved_w, saved_h = 1280, 820

    saved_x, saved_y = None, None

    is_maximized_saved = False

    if os.path.exists(CONFIG_FILE):

        try:

            with open(CONFIG_FILE, "r", encoding="utf-8") as rf:

                cfg_obj = json.load(rf)

            s_dict = cfg_obj.get("settings", {})

            b = cfg_obj.get("playerWinBounds") or s_dict.get("playerWinBounds")

            if not b:

                wr = cfg_obj.get("windowRect") or s_dict.get("windowRect")

                if isinstance(wr, dict):

                    b = {"w": wr.get("width"), "h": wr.get("height"), "x": wr.get("x"), "y": wr.get("y"), "is_maximized": wr.get("is_maximized", False)}

            if isinstance(b, dict):

                bw = int(b.get("w") or b.get("width") or 0)

                bh = int(b.get("h") or b.get("height") or 0)

                bx = b.get("x")

                by = b.get("y")

                is_maximized_saved = bool(b.get("is_maximized", False) or b.get("is_fullscreen", False))

                saved_x, saved_y, saved_w, saved_h = validate_or_center_window_coords(bx, by, bw, bh, 1280, 820)

        except Exception:

            pass

    # 兜底校验：确保首次打开或无配置时也始终在当前主屏幕内优雅显示

    saved_x, saved_y, saved_w, saved_h = validate_or_center_window_coords(saved_x, saved_y, saved_w, saved_h, 1280, 820)

    win_kwargs = {
        "title": "Aura Prism",
        "url": html_url,
        "js_api": api,
        "width": saved_w,
        "height": saved_h,
        "min_size": (580, 520),
        "resizable": True,
        "frameless": True,
        "easy_drag": False,
        "background_color": "#0b0b10"
    }
    if saved_x is not None and saved_y is not None:
        win_kwargs["x"] = saved_x
        win_kwargs["y"] = saved_y
    win = webview.create_window(**win_kwargs)
    start_player_geometry_daemon()
    api.bind_window(win)
    api._normal_bounds = (saved_x, saved_y, saved_w, saved_h)

    def on_window_closing():

        hwnd = user32.FindWindowW(None, "Aura Prism")

        if hwnd:

            record_player_window_state(hwnd)

        action = bridge.LATEST_SETTINGS.get("closeWindowAction", "minimize")

        if action == "minimize":

            try:
                persist_player_config({
                    "version": 10,
                    "lyricOffsetMs": bridge.LATEST_OFFSET_MS,
                    "settings": bridge.LATEST_SETTINGS
                })
            except Exception:
                pass

            try:

                win.hide()  # 隐藏窗口并从系统任务栏移除图标

            except Exception:

                if hwnd:

                    user32.ShowWindow(hwnd, 0)  # SW_HIDE

            return False  # 阻止销毁，保留在系统托盘

        try:
            persist_player_config({
                "version": 10,
                "lyricOffsetMs": bridge.LATEST_OFFSET_MS,
                "settings": bridge.LATEST_SETTINGS
            })
        except Exception:
            pass
        return True       # 退出程序

    win.events.closing += on_window_closing

    def on_win_loaded():
        hwnd = api._get_hwnd() or user32.FindWindowW(None, "Aura Prism")
        if hwnd and user32.IsWindow(hwnd):
            try:
                GWL_STYLE = -16
                GWLP_WNDPROC = -4
                WS_MAXIMIZEBOX = 0x00010000
                WS_MINIMIZEBOX = 0x00020000
                WS_SYSMENU = 0x00080000
                WS_THICKFRAME = 0x00040000
                WS_CAPTION = 0x00C00000
                WM_NCCALCSIZE = 0x0083
                WM_NCHITTEST = 0x0084
                WM_GETMINMAXINFO = 0x0024
                WM_GETTITLEBARINFOEX = 0x033F
                class MINMAXINFO(ctypes.Structure):
                    _fields_ = [
                        ("ptReserved", POINT2),
                        ("ptMaxSize", POINT2),
                        ("ptMaxPosition", POINT2),
                        ("ptMinTrackSize", POINT2),
                        ("ptMaxTrackSize", POINT2),
                    ]
                class WINDOWPOS(ctypes.Structure):
                    _fields_ = [
                        ("hwnd", wintypes.HWND),
                        ("hwndInsertAfter", wintypes.HWND),
                        ("x", ctypes.c_int),
                        ("y", ctypes.c_int),
                        ("cx", ctypes.c_int),
                        ("cy", ctypes.c_int),
                        ("flags", wintypes.UINT),
                    ]
                class TITLEBARINFOEX(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", wintypes.DWORD),
                        ("rcTitleBar", RECT),
                        ("rgstate", wintypes.DWORD * 6),
                        ("rgrect", RECT * 6),
                    ]
                native_form = getattr(win, "native", None)
                def _setup_snap_layouts():
                    try:
                        cur_style = user32.GetWindowLongW(hwnd, GWL_STYLE)
                        user32.SetWindowLongW(hwnd, GWL_STYLE, cur_style | WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_SYSMENU | WS_THICKFRAME | WS_CAPTION)
                        if dwmapi:
                            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4)
                            dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1)), 4)
                        if not getattr(api, "_top_wndproc_hooked", False):
                            api._top_wndproc_hooked = True
                            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
                            user32.SetWindowLongPtrW.restype = ctypes.c_void_p
                            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                            user32.CallWindowProcW.restype = ctypes.c_ssize_t
                            user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                            user32.DefWindowProcW.restype = ctypes.c_ssize_t
                            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                            def _top_wndproc(h, msg, wp, lp):
                                if msg == WM_NCCALCSIZE and wp:
                                    return 0
                                if msg == WM_GETMINMAXINFO and lp:
                                    try:
                                        mmi = ctypes.cast(lp, ctypes.POINTER(MINMAXINFO)).contents
                                        hmon = user32.MonitorFromWindow(h, 2)
                                        if hmon:
                                            mi = MONITORINFO_LOCAL()
                                            mi.cbSize = ctypes.sizeof(MONITORINFO_LOCAL)
                                            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                                                mon = mi.rcMonitor
                                                if getattr(api, "_is_fullscreen", False):
                                                    mmi.ptMaxPosition.x = 0
                                                    mmi.ptMaxPosition.y = 0
                                                    mmi.ptMaxSize.x = mon.right - mon.left
                                                    mmi.ptMaxSize.y = mon.bottom - mon.top
                                                    mmi.ptMaxTrackSize.x = mon.right - mon.left
                                                    mmi.ptMaxTrackSize.y = mon.bottom - mon.top
                                                else:
                                                    work = mi.rcWork
                                                    mmi.ptMaxPosition.x = abs(work.left - mon.left)
                                                    mmi.ptMaxPosition.y = abs(work.top - mon.top)
                                                    mmi.ptMaxSize.x = work.right - work.left
                                                    mmi.ptMaxSize.y = work.bottom - work.top
                                                    mmi.ptMaxTrackSize.x = work.right - work.left
                                                    mmi.ptMaxTrackSize.y = work.bottom - work.top
                                        dpi = 96
                                        if hasattr(user32, "GetDpiForWindow"):
                                            dpi = user32.GetDpiForWindow(h) or 96
                                        scale = dpi / 96.0
                                        mmi.ptMinTrackSize.x = int(round(580 * scale))
                                        mmi.ptMinTrackSize.y = int(round(520 * scale))
                                        return 0
                                    except Exception:
                                        pass
                                if msg == 0x0046 and lp and not getattr(api, "_is_fullscreen", False): # WM_WINDOWPOSCHANGING
                                    try:
                                        wp_struct = ctypes.cast(lp, ctypes.POINTER(WINDOWPOS)).contents
                                        if not (wp_struct.flags & 0x0001): # not SWP_NOSIZE
                                            is_max = False
                                            if hasattr(user32, "IsZoomed") and user32.IsZoomed(h):
                                                is_max = True
                                            if not is_max:
                                                dpi = 96
                                                if hasattr(user32, "GetDpiForWindow"):
                                                    dpi = user32.GetDpiForWindow(h) or 96
                                                scale = dpi / 96.0
                                                min_w = int(round(580 * scale))
                                                min_h = int(round(520 * scale))
                                                if wp_struct.cx > 0 and wp_struct.cx < min_w:
                                                    wp_struct.cx = min_w
                                                if wp_struct.cy > 0 and wp_struct.cy < min_h:
                                                    wp_struct.cy = min_h
                                    except Exception:
                                        pass
                                if msg == 0x0232: # WM_EXITSIZEMOVE
                                    try:
                                        if not (hasattr(user32, "IsZoomed") and user32.IsZoomed(h)) and not getattr(api, "_is_fullscreen", False):
                                            win_rc = RECT()
                                            user32.GetWindowRect(h, ctypes.byref(win_rc))
                                            cur_w = win_rc.right - win_rc.left
                                            cur_h = win_rc.bottom - win_rc.top
                                            dpi = 96
                                            if hasattr(user32, "GetDpiForWindow"):
                                                dpi = user32.GetDpiForWindow(h) or 96
                                            scale = dpi / 96.0
                                            min_w = int(round(580 * scale))
                                            min_h = int(round(520 * scale))
                                            if cur_w < min_w or cur_h < min_h:
                                                user32.SetWindowPos(h, 0, 0, 0, max(cur_w, min_w), max(cur_h, min_h), 0x0002 | 0x0004 | 0x0010)
                                    except Exception:
                                        pass
                                if msg == WM_GETTITLEBARINFOEX and lp:
                                    try:
                                        old = getattr(api, "_old_top_wndproc", None)
                                        if old:
                                            user32.CallWindowProcW(old, h, msg, wp, lp)
                                        tbi = ctypes.cast(lp, ctypes.POINTER(TITLEBARINFOEX)).contents
                                        win_rc = RECT()
                                        user32.GetWindowRect(h, ctypes.byref(win_rc))
                                        dpi = 96
                                        if hasattr(user32, "GetDpiForWindow"):
                                            dpi = user32.GetDpiForWindow(h) or 96
                                        scale = dpi / 96.0
                                        btn_w = int(round(48 * scale))
                                        btn_h = int(round(64 * scale))
                                        pad_r = int(round(13 * scale))
                                        close_w = int(round(48 * scale))
                                        gap = int(round(4 * scale))
                                        max_right = win_rc.right - pad_r - close_w - gap
                                        max_left = max_right - btn_w
                                        max_top = win_rc.top + int(round(12 * scale))
                                        max_bottom = win_rc.top + btn_h
                                        tbi.rcTitleBar.left = win_rc.left
                                        tbi.rcTitleBar.top = win_rc.top
                                        tbi.rcTitleBar.right = win_rc.right
                                        tbi.rcTitleBar.bottom = max_bottom
                                        tbi.rgstate[0] = 0
                                        tbi.rgstate[3] = 0
                                        tbi.rgrect[3].left = max_left
                                        tbi.rgrect[3].top = max_top
                                        tbi.rgrect[3].right = max_right
                                        tbi.rgrect[3].bottom = max_bottom
                                        return 1
                                    except Exception:
                                        pass
                                if msg == WM_NCHITTEST and not getattr(api, "_is_fullscreen", False):
                                    dpi = 96
                                    if hasattr(user32, "GetDpiForWindow"):
                                        dpi = user32.GetDpiForWindow(h) or 96
                                    scale = dpi / 96.0
                                    btn_w = int(round(48 * scale))
                                    btn_h = int(round(64 * scale))
                                    pad_r = int(round(13 * scale))
                                    close_w = int(round(48 * scale))
                                    gap = int(round(4 * scale))
                                    x = lp & 0xffff
                                    if x > 0x7fff:
                                        x -= 0x10000
                                    y = (lp >> 16) & 0xffff
                                    if y > 0x7fff:
                                        y -= 0x10000
                                    pt = wintypes.POINT(x, y)
                                    user32.ScreenToClient(h, ctypes.byref(pt))
                                    rc = wintypes.RECT()
                                    user32.GetClientRect(h, ctypes.byref(rc))
                                    w = rc.right - rc.left
                                    # 如果光标在最大化按钮坐标范围内，返回 9 (HTMAXBUTTON) 触发 Win+Z 贴边布局
                                    if (w - pad_r - close_w - gap - btn_w) <= pt.x < (w - pad_r - close_w - gap) and 0 <= pt.y < btn_h:
                                        return 9
                                    # 标题栏右上角按钮区域（最小化/最大化/关闭）严格禁用一切调整大小判定，确保关闭操作绝对无冲突
                                    if pt.y < btn_h and pt.x >= (w - pad_r - close_w - gap - btn_w * 2 - int(round(30 * scale))):
                                        pass
                                    elif not user32.IsZoomed(h):
                                        border = int(round(8 * scale))
                                        if pt.x < border and pt.y < border:
                                            return 13
                                        # 右上角调整大小逻辑完全移除 (HTTOPRIGHT 14 移除)
                                        if pt.x < border and pt.y >= rc.bottom - border:
                                            return 16
                                        if pt.x >= w - border and pt.y >= rc.bottom - border:
                                            return 17
                                        if pt.x < border:
                                            return 10
                                        if pt.x >= w - border:
                                            return 11
                                        if pt.y < border:
                                            return 12
                                        if pt.y >= rc.bottom - border:
                                            return 15
                                if msg == 0x00A1 and wp == 9: # WM_NCLBUTTONDOWN on HTMAXBUTTON
                                    if user32.IsZoomed(h):
                                        user32.ShowWindow(h, 9)
                                    else:
                                        user32.ShowWindow(h, 3)
                                    new_max = bool(user32.IsZoomed(h))
                                    def _async_notify(val):
                                        def _t():
                                            try:
                                                time.sleep(0.04)
                                                w = getattr(api, "_win", None)
                                                if w:
                                                    w.evaluate_js(f"window.__onWindowMaximizedChanged && window.__onWindowMaximizedChanged({str(val).lower()});")
                                            except Exception:
                                                pass
                                        threading.Thread(target=_t, daemon=True).start()
                                    _async_notify(new_max)
                                    return 0
                                if msg in (0x007E, 0x02E0): # WM_DISPLAYCHANGE / WM_DPICHANGED
                                    try:
                                        _trigger_display_env_refresh("wm_display" if msg == 0x007E else "wm_dpi")
                                    except Exception:
                                        pass
                                old = getattr(api, "_old_top_wndproc", None)
                                if old:
                                    return user32.CallWindowProcW(old, h, msg, wp, lp)
                                return user32.DefWindowProcW(h, msg, wp, lp)
                            api._top_wndproc_cb = WNDPROC(_top_wndproc)
                            api._old_top_wndproc = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(api._top_wndproc_cb, ctypes.c_void_p))
                            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
                            api._last_hmon = user32.MonitorFromWindow(hwnd, 2)
                    except Exception:
                        pass
                try:
                    if native_form is not None and getattr(native_form, "InvokeRequired", False) and 'Action' in globals() and Action:
                        native_form.Invoke(Action(_setup_snap_layouts))
                    else:
                        _setup_snap_layouts()
                except Exception:
                    _setup_snap_layouts()
                try:
                    import Microsoft.Win32
                    if not getattr(api, "_sys_display_cb", None):
                        api._sys_display_cb = lambda s, e: _trigger_display_env_refresh("system_display_change")
                        Microsoft.Win32.SystemEvents.DisplaySettingsChanged += api._sys_display_cb
                except Exception:
                    pass
            except Exception:
                pass
        fx, fy, fw, fh = validate_or_center_window_coords(saved_x, saved_y, saved_w, saved_h, 1280, 820)

        if hwnd:

            # 先精确还原普通状态的绝对物理位置与尺寸（确定屏幕归属）

            user32.SetWindowPos(

                hwnd, 0,

                fx, fy, fw, fh,

                0x0004 | 0x0040 # SWP_NOZORDER | SWP_SHOWWINDOW

            )

            if is_maximized_saved:

                # 全屏退出或者最大化退出统一记忆为最大化状态恢复

                user32.ShowWindow(hwnd, 3) # 3 = SW_MAXIMIZE

        else:

            try: win.move(fx, fy)

            except Exception: pass

            if fw and fh:

                try: win.resize(fw, fh)

                except Exception: pass

            if is_maximized_saved:

                try: win.maximize()

                except Exception: pass

        # 主界面记忆：始终恢复全屏前的普通窗口位置，绝不自动进入全屏

        _sync_child_workers_async(bool(bridge.LATEST_SETTINGS.get("dtEnabled")), bool(bridge.LATEST_SETTINGS.get("tbEnabled")), bool(bridge.LATEST_SETTINGS.get("capsuleEnabled")))

        # 后台静默预热设置面板进程（假关闭常驻），使首次点击设置也能瞬间打开

        def _prewarm_settings():

            time.sleep(0.35)

            launch_settings_process(start_hidden=True)

        threading.Thread(target=_prewarm_settings, daemon=True).start()

        if INITIAL_THEME_IMPORT_RES:

            ok = INITIAL_THEME_IMPORT_RES.get("ok", False)

            msg = INITIAL_THEME_IMPORT_RES.get("message") or (f"主题配置导入成功: {INITIAL_THEME_IMPORT_RES.get('filename')}" if ok else f"主题导入失败: {INITIAL_THEME_IMPORT_RES.get('error')}")

            is_warn_str = "false" if ok else "true"

            def _show_toast():

                time.sleep(1.2)

                try:

                    win.evaluate_js(f'if (typeof showBanner === "function") showBanner({json.dumps(msg)}, {is_warn_str});')

                except Exception:

                    pass

            threading.Thread(target=_show_toast, daemon=True).start()

    _display_refresh_lock = threading.Lock()
    _display_refresh_timer = [None]

    def _trigger_display_env_refresh(reason: str = "display_change"):
        try:
            with _display_refresh_lock:
                old_t = _display_refresh_timer[0]
                if old_t is not None:
                    try:
                        old_t.cancel()
                    except Exception:
                        pass
                def _do_refresh():
                    try:
                        nf = getattr(win, "native", None)
                        if nf is not None:
                            def _ui_refresh():
                                try:
                                    import System.Windows.Forms as WinForms
                                    for ctrl in nf.Controls:
                                        try:
                                            ctrl.Visible = True
                                            ctrl.Dock = WinForms.DockStyle.Fill
                                            ctrl.BringToFront()
                                        except Exception:
                                            pass
                                        try:
                                            controller = getattr(ctrl, "CoreWebView2Controller", None)
                                            if controller is not None:
                                                controller.IsVisible = True
                                                controller.Bounds = nf.ClientRectangle
                                                controller.NotifyParentWindowPositionChanged()
                                        except Exception:
                                            pass
                                    nf.PerformLayout()
                                    nf.Invalidate(True)
                                except Exception:
                                    pass
                            if getattr(nf, "InvokeRequired", False) and 'Action' in globals() and Action:
                                nf.BeginInvoke(Action(_ui_refresh))
                            else:
                                _ui_refresh()
                        if reason in ("wm_display", "system_display_change", "display_change"):
                            try:
                                bridge.force_audio_reconnect()
                            except Exception:
                                pass
                        try:
                            win.evaluate_js("if(typeof window.__onDisplayEnvironmentChanged === 'function') window.__onDisplayEnvironmentChanged();")
                        except Exception:
                            pass
                    except Exception:
                        pass
                t = threading.Timer(0.10, _do_refresh)
                t.daemon = True
                _display_refresh_timer[0] = t
                t.start()
        except Exception:
            pass

    def on_win_geometry_change(*args):

        try:

            hwnd_w = api._get_hwnd() or user32.FindWindowW(None, "Aura Prism")

            if hwnd_w:

                record_player_window_state(hwnd_w)
                cur_hmon = user32.MonitorFromWindow(hwnd_w, 2)
                prev_hmon = getattr(api, "_last_hmon", None)
                if cur_hmon and cur_hmon != prev_hmon:
                    api._last_hmon = cur_hmon
                    _trigger_display_env_refresh("monitor_moved")

        except Exception:

            pass

    win.events.loaded += on_win_loaded

    # 启动后台 Loopback 真实左右声道音频频谱与峰值同步线程

    def bg_audio_spectrum_loop():

        try:

            import clr

            app_data = os.path.join(os.environ.get("APPDATA", ""), "ThefenMediaPlayer")

            dll_p = os.path.join(app_data, "ThefenTaskbarScanner_v16.dll")

            if os.path.exists(dll_p):

                clr.AddReference(dll_p)

                import ThefenTaskbarScannerNs

                analyzer = getattr(ThefenTaskbarScannerNs, "AudioLoopbackAnalyzer", None)

                if analyzer:

                    analyzer.EnsureStarted()

                    while True:

                        time.sleep(0.04)

                        csv_data = str(analyzer.GetSpectrumCsv())

                        if csv_data:

                            win.evaluate_js(f"window.onNativeSpectrum && window.onNativeSpectrum('{csv_data}')")

        except Exception:

            pass

    # threading.Thread(target=bg_audio_spectrum_loop, daemon=True).start()  # Disabled: reduces idle CPU/IPC thrashing

    win.events.moved += on_win_geometry_change

    win.events.resized += on_win_geometry_change

    def on_main_win_closed():
        global SETTINGS_PROC, DESKTOP_PROC, TASKBAR_PROC, CAPSULE_PROC
        for p in (SETTINGS_PROC, DESKTOP_PROC, TASKBAR_PROC, CAPSULE_PROC):
            if p and p.poll() is None:
                try: p.terminate()
                except Exception: pass
        os._exit(0)

    win.events.closed += on_main_win_closed

    webview.start(debug=False)

