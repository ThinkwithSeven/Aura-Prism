import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
import time
import webview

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

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32
dwmapi = getattr(ctypes.windll, "dwmapi", None)

ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
MUTEX_ALL_ACCESS = 0x001F0001

# 单例锁：撞锁时不再立即 os._exit(0)，而是等待旧实例真正退出后接管。
# 旧实现让父进程无法区分"启动成功"和"撞锁自杀"，用户来回开关时新进程在
# 建窗口前就静默退出，表现为桌面歌词打不开。
def _acquire_desktop_singleton():
    # 1. 先尝试创建；若旧实例已退出，mutex 已自动释放，这里必然拿到创建权
    mutex = kernel32.CreateMutexW(None, False, "Global\\ThefenMediaPlayer_DesktopLyric_Mutex_v10")
    if kernel32.GetLastError() != ERROR_ALREADY_EXISTS:
        return mutex, True
    # 2. 撞锁：打开旧实例持有的那个 mutex 句柄，等它释放（等进程退出后锁自动释放）
    existing = kernel32.OpenMutexW(MUTEX_ALL_ACCESS, False, "Global\\ThefenMediaPlayer_DesktopLyric_Mutex_v10")
    deadline = time.time() + 0.5
    while time.time() < deadline:
        r = kernel32.WaitForSingleObject(existing, 100)
        if r in (WAIT_OBJECT_0, WAIT_ABANDONED):
            return mutex, True
    return mutex, False

_DT_MUTEX, _DT_ACQUIRED = _acquire_desktop_singleton()
if not _DT_ACQUIRED:
    # 互斥锁已被占用，坚决退出，杜绝打开多个窗口
    os._exit(0)

def get_exe_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

EXE_BASE_DIR = get_exe_dir()
_user_local = os.getenv("LOCALAPPDATA", os.path.expanduser("~"))
_aura_dir = os.path.join(_user_local, "AuraPrism")
_thefen_dir = os.path.join(_user_local, "ThefenMediaPlayer")
APP_DATA_DIR = _aura_dir if (os.path.isdir(_aura_dir) or not os.path.isdir(_thefen_dir)) else _thefen_dir
os.makedirs(APP_DATA_DIR, exist_ok=True)
if not os.path.isfile(os.path.join(APP_DATA_DIR, "player_config.json")) and os.path.isfile(os.path.join(_thefen_dir, "player_config.json")):
    try:
        import shutil
        shutil.copy2(os.path.join(_thefen_dir, "player_config.json"), os.path.join(APP_DATA_DIR, "player_config.json"))
    except Exception:
        pass
os.makedirs(APP_DATA_DIR, exist_ok=True)
CONFIG_FILE = os.path.join(APP_DATA_DIR, "player_config.json")
POS_MEMORY_FILE = os.path.join(APP_DATA_DIR, "desktop_rect_v11.json")

try:
    wv2_dir = os.path.join(APP_DATA_DIR, "webview_data_desktop")
    os.makedirs(wv2_dir, exist_ok=True)
    gpu_enabled = True
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f_cfg:
                cfg = json.load(f_cfg)
                s = cfg.get("settings", cfg)
                gpu_enabled = bool(s.get("gpuAccelEnabled", True))
        except Exception:
            pass
    if not gpu_enabled:
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--disable-gpu --disable-gpu-compositing"
    else:
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
            "--ignore-gpu-blocklist --enable-gpu-rasterization --enable-oop-rasterization "
            "--enable-accelerated-2d-canvas --enable-zero-copy --disable-software-rasterizer "
            "--use-angle=d3d11 --disable-gpu-watchdog --disable-background-timer-throttling --disable-backgrounding-occluded-windows --disable-renderer-backgrounding --enable-features=CanvasOopRasterization,DirectComposition --disable-features=CalculateNativeWinOcclusion,IntensiveWakeupThrottling"
        )
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = wv2_dir
except Exception:
    pass

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_POPUP = -2147483648
WS_VISIBLE = 0x10000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000
WS_SYSMENU = 0x00080000

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
VK_LBUTTON = 0x01
LWA_COLORKEY = 0x00000001
LWA_ALPHA = 0x00000002
CHROMA_KEY_COLORREF = 0x00000000
SRCCOPY = 0x00CC0020
MONITOR_DEFAULTTONEAREST = 2

WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_COLOR_NONE = 0xFFFFFFFE

class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

class POINT2(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]

class MARGINS(ctypes.Structure):
    _fields_ = [("cxLeftWidth", ctypes.c_int), ("cxRightWidth", ctypes.c_int), ("cyTopHeight", ctypes.c_int), ("cyBottomHeight", ctypes.c_int)]

class DWM_BLURBEHIND(ctypes.Structure):
    _fields_ = [
        ("dwFlags", wintypes.DWORD),
        ("fEnable", wintypes.BOOL),
        ("hRgnBlur", wintypes.HRGN),
        ("fTransitionOnMaximized", wintypes.BOOL),
    ]

class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT2),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT2)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
shell32 = ctypes.windll.shell32
try:
    shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    shell32.SHQueryUserNotificationState.restype = ctypes.c_long
except Exception:
    pass
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, ctypes.c_uint, ctypes.c_uint]
user32.GetMessageW.restype = wintypes.BOOL

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
gdi32.BitBlt.restype = wintypes.BOOL
gdi32.GetBitmapBits.argtypes = [wintypes.HBITMAP, ctypes.c_long, ctypes.c_void_p]
gdi32.GetBitmapBits.restype = ctypes.c_long
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL

try:
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = ctypes.c_uint
except Exception:
    pass

def get_window_dpi_scale(hwnd: int) -> float:
    if hwnd and hasattr(user32, "GetDpiForWindow"):
        try:
            dpi = user32.GetDpiForWindow(hwnd)
            if dpi >= 72:
                return float(dpi) / 96.0
        except Exception:
            pass
    return 1.0

def get_monitor_bounds_for_hwnd(hwnd: int) -> tuple:
    try:
        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if hmon:
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                return (mi.rcMonitor.left, mi.rcMonitor.top, mi.rcMonitor.right, mi.rcMonitor.bottom)
    except Exception:
        pass
    return (0, 0, 1920, 1080)

def sample_region_bright_ratio(rect: RECT) -> float:
    """仅对歌词窗口的下边缘一行像素进行高速采样，防止背景上方亮色干扰导致反色无法及时切换"""
    w = rect.right - rect.left
    h = rect.bottom - rect.top
    if w < 100 or h < 20:
        return 0.0

    hdc_scr = user32.GetDC(None)
    if not hdc_scr:
        return 0.0

    sw, sh = 48, 4  # 仅采样底部 4 像素高的微型条带
    total_bright = 0
    total_pixels = 0
    hdc_mem = gdi32.CreateCompatibleDC(hdc_scr)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_scr, sw, sh)

    try:
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        buf_len = sw * sh * 4
        buf = (ctypes.c_ubyte * buf_len)()

        # 锁定在窗口底部边缘上方 6 像素处进行横向扫描
        sample_y = rect.bottom - 8
        sample_xs = [
            rect.left + int(w * 0.20),
            rect.left + int(w * 0.40),
            rect.left + int(w * 0.60),
            rect.left + int(w * 0.80),
        ]

        for sx in sample_xs:
            if gdi32.BitBlt(hdc_mem, 0, 0, sw, sh, hdc_scr, int(sx), int(sample_y), SRCCOPY):
                copied = gdi32.GetBitmapBits(hbmp, buf_len, ctypes.byref(buf))
                if copied >= buf_len:
                    for idx in range(0, buf_len, 8):  # 隔点抽样提速
                        b = buf[idx]
                        g = buf[idx + 1]
                        r = buf[idx + 2]
                        lum = (r * 77 + g * 150 + b * 29) >> 8
                        total_pixels += 1
                        if lum >= 178:  # 亮度阈值
                            total_bright += 1

        gdi32.SelectObject(hdc_mem, old_obj)
    except Exception:
        pass
    finally:
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_scr)

    if total_pixels <= 0:
        return 0.0
    return float(total_bright) / float(total_pixels)

def get_resource_path(rel_path: str) -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, rel_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)

def start_parent_watchdog():
    parent_pid = 0
    for i, arg in enumerate(sys.argv):
        if arg == "--parent-pid" and i + 1 < len(sys.argv):
            try:
                parent_pid = int(sys.argv[i + 1])
            except Exception:
                pass
    if parent_pid <= 0:
        return

    def _watch():
        SYNCHRONIZE = 0x00100000
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        while True:
            h_proc = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, parent_pid)
            if not h_proc:
                os._exit(0)
            exit_code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(h_proc, ctypes.byref(exit_code)) and exit_code.value != 259:
                kernel32.CloseHandle(h_proc)
                os._exit(0)
            kernel32.CloseHandle(h_proc)
            time.sleep(0.15)

    threading.Thread(target=_watch, daemon=True).start()

def extract_hwnd_safe(native_form) -> int:
    try:
        h = native_form.Handle
        if isinstance(h, int):
            return h
        if hasattr(h, "ToInt64"):
            return int(h.ToInt64())
        if hasattr(h, "ToInt32"):
            return int(h.ToInt32())
    except Exception:
        pass
    return 0

def apply_hwnd_layered_transparency(hwnd: int, passthrough: bool = False):
    if not hwnd:
        return
    try:
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        clean_style = (style & ~(WS_CAPTION | WS_THICKFRAME | WS_BORDER | WS_DLGFRAME | WS_SYSMENU)) | WS_POPUP | WS_VISIBLE
        if clean_style != style:
            user32.SetWindowLongW(hwnd, GWL_STYLE, clean_style)

        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        target_ex = ex_style | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TOPMOST
        if passthrough:
            target_ex |= WS_EX_TRANSPARENT
        else:
            target_ex &= ~WS_EX_TRANSPARENT
        if target_ex != ex_style:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, target_ex)

        user32.SetLayeredWindowAttributes(hwnd, CHROMA_KEY_COLORREF, 255, LWA_COLORKEY)

        if dwmapi:
            border_none = ctypes.c_uint(DWMWA_COLOR_NONE)
            dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border_none), ctypes.sizeof(border_none))
            corner_pref = ctypes.c_uint(1)
            dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))

            # 彻底禁用系统材质背景（Mica/Acrylic/灰底），防止任务管理器/主题变更时背景变灰
            try:
                none_val = ctypes.c_uint(1)
                dwmapi.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(none_val), ctypes.sizeof(none_val))
                mica_off = ctypes.c_int(0)
                dwmapi.DwmSetWindowAttribute(hwnd, 1029, ctypes.byref(mica_off), ctypes.sizeof(mica_off))
            except Exception:
                pass

            margins = MARGINS(0, 0, 0, 0)
            dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
            bb = DWM_BLURBEHIND(0x00000001, False, None, False)
            dwmapi.DwmEnableBlurBehindWindow(hwnd, ctypes.byref(bb))
    except Exception:
        pass

def configure_underlay_bg_hwnd(bg_hwnd: int):
    if not bg_hwnd or not user32.IsWindow(bg_hwnd):
        return
    try:
        style = user32.GetWindowLongW(bg_hwnd, GWL_STYLE)
        clean_style = (style & ~(WS_CAPTION | WS_THICKFRAME | WS_BORDER | WS_DLGFRAME | WS_SYSMENU)) | WS_POPUP
        user32.SetWindowLongW(bg_hwnd, GWL_STYLE, clean_style)

        ex_style = user32.GetWindowLongW(bg_hwnd, GWL_EXSTYLE)
        target_ex = ex_style | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        user32.SetWindowLongW(bg_hwnd, GWL_EXSTYLE, target_ex)

        if dwmapi:
            border_none = ctypes.c_uint(DWMWA_COLOR_NONE)
            dwmapi.DwmSetWindowAttribute(bg_hwnd, DWMWA_BORDER_COLOR, ctypes.byref(border_none), ctypes.sizeof(border_none))
            corner_round = ctypes.c_uint(2)
            dwmapi.DwmSetWindowAttribute(bg_hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner_round), ctypes.sizeof(corner_round))
    except Exception:
        pass

def apply_desktop_clean_transparency(api_obj, win_obj, hide_from_taskbar_once: bool = False):
    if api_obj and api_obj._hwnd and user32.IsWindow(api_obj._hwnd):
        apply_hwnd_layered_transparency(api_obj._hwnd, api_obj._is_locked)

    if win_obj:
        try:
            import clr
            clr.AddReference("System.Drawing")
            clr.AddReference("System.Windows.Forms")
            import System.Drawing
            import System.Windows.Forms

            native_form = getattr(win_obj, "native", None)
            if native_form:
                # 解绑 pywebview 自带的 on_system_theme_changed 监听器，阻止其在系统事件时强行开启 Mica (attribute 38=2)
                try:
                    import Microsoft.Win32
                    if hasattr(native_form, "on_system_theme_changed"):
                        Microsoft.Win32.SystemEvents.UserPreferenceChanged -= native_form.on_system_theme_changed
                except Exception:
                    pass

                # 挂载我们自己的系统事件监听器，确保无论是主题变更、任务管理器重启还是分辨率重置，都即时恢复完全透明
                if not getattr(native_form, "_thefen_sys_hooked", False):
                    native_form._thefen_sys_hooked = True
                    def _sys_event_cb(sender, e):
                        try:
                            apply_desktop_clean_transparency(api_obj, win_obj, False)
                        except Exception:
                            pass
                    try:
                        import Microsoft.Win32
                        Microsoft.Win32.SystemEvents.UserPreferenceChanged += _sys_event_cb
                        Microsoft.Win32.SystemEvents.DisplaySettingsChanged += _sys_event_cb
                    except Exception:
                        pass

                def _ui_work():
                    try:
                        native_form.FormBorderStyle = getattr(System.Windows.Forms.FormBorderStyle, "None")
                        native_form.MinimumSize = System.Drawing.Size(0, 0)
                        native_form.MaximumSize = System.Drawing.Size(0, 0)
                        if hide_from_taskbar_once:
                            native_form.ShowInTaskbar = False
                        black_col = System.Drawing.Color.FromArgb(255, 0, 0, 0)
                        trans_col = System.Drawing.Color.FromArgb(0, 0, 0, 0)
                        native_form.BackColor = black_col
                        native_form.TransparencyKey = black_col
                        for ctrl in native_form.Controls:
                            ctrl.BackColor = black_col
                            if hasattr(ctrl, "DefaultBackgroundColor"):
                                ctrl.DefaultBackgroundColor = trans_col
                            controller = getattr(ctrl, "CoreWebView2Controller", None)
                            if controller is not None and hasattr(controller, "DefaultBackgroundColor"):
                                controller.DefaultBackgroundColor = trans_col
                        h = extract_hwnd_safe(native_form)
                        if h:
                            if api_obj is not None:
                                api_obj._hwnd = h
                            apply_hwnd_layered_transparency(h, api_obj._is_locked if api_obj else False)
                            if api_obj is not None and api_obj._center_lock_x:
                                api_obj.enforce_horizontal_center()

                        # 彻底移除冗余的 _bg_form 底板窗体，杜绝额外渲染黑色圆角矩形
                        pass
                    except Exception:
                        pass

                if getattr(native_form, "InvokeRequired", False):
                    native_form.BeginInvoke(System.Windows.Forms.MethodInvoker(_ui_work))
                else:
                    _ui_work()
        except Exception:
            pass

class MONITORINFO_LOCAL(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD)
    ]

class DesktopLyricAPI:
    def __init__(self):
        self._hwnd = None
        self._bg_form = None
        self._bg_hwnd = None
        self._is_locked = False
        self._show_unlock_pill = True
        self._center_lock_x = False
        self._smart_invert_enabled = True
        self._is_smart_inverted = False
        self._pending_invert_target = None
        self._pending_invert_count = 0
        self._last_invert_switch_ts = 0.0
        self._unlock_hovering = False
        self._mouse_inside = False
        self._win_ref = None
        self._interacting = False
        self._hook_lbutton_down = False
        self._logical_height = 175
        self._logical_width = 760
        self._client_css_w = 760.0
        self._min_css_w = 340.0
        self._btn_rects = {}
        self._show_controls = True
        self._controls_count = "all"
        self._ctrl_scale = 0.90
        self._ctrl_gap = 14.0
        self._top_margin = 8.0
        self._show_bg = True
        self._bg_opacity = 50
        self._bg_visible_state = False
        self._last_bg_alpha_byte = -1
        self._last_cfg_mtime = 0.0
        self._current_monitor_rect = None
        self._page_loaded = False
        self.sync_from_disk_config()

    def _safe_show_flag(self) -> int:
        return SWP_SHOWWINDOW

    def sync_from_disk_config(self):
        if not os.path.exists(CONFIG_FILE):
            return
        try:
            mtime = os.path.getmtime(CONFIG_FILE)
            if mtime <= self._last_cfg_mtime:
                return
            self._last_cfg_mtime = mtime
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            s = cfg.get("settings", cfg)
            if isinstance(s, dict):
                self._is_locked = bool(s.get("dtLocked", False))
                self._show_unlock_pill = bool(s.get("dtShowLockWhenLocked", True))
                self._center_lock_x = bool(s.get("dtCenterLockX", False))
                self._smart_invert_enabled = bool(s.get("dtSmartInvert", True))
                self._show_bg = bool(s.get("dtShowBg", True))
                self._bg_opacity = int(s.get("dtBgOpacity", 50))
        except Exception:
            pass

    def save_window_rect(self):
        try:
            h = self._get_hwnd()
            if not h:
                return
            r = RECT()
            if user32.GetWindowRect(h, ctypes.byref(r)):
                w = int(r.right - r.left)
                ht = int(r.bottom - r.top)
                if w >= 320 and ht >= 72:
                    with open(POS_MEMORY_FILE, "w", encoding="utf-8") as f:
                        json.dump({"x": int(r.left), "y": int(r.top), "w": w, "h": ht}, f)
        except Exception:
            pass

    def restore_window_rect(self):
        try:
            if not os.path.exists(POS_MEMORY_FILE):
                return
            with open(POS_MEMORY_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            h = self._get_hwnd()
            if not h or not isinstance(d, dict):
                return
            r = RECT()
            if not user32.GetWindowRect(h, ctypes.byref(r)):
                return
            nx = int(d.get("x", r.left))
            ny = int(d.get("y", r.top))
            nw = max(320, int(d.get("w", r.right - r.left)))
            nh = max(72, int(d.get("h", r.bottom - r.top)))

            # 连续执行两次 SetWindowPos，兼容跨不同 DPI 显示器移动时的尺寸锁定
            user32.SetWindowPos(h, HWND_TOPMOST, nx, ny, nw, nh, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            user32.SetWindowPos(h, HWND_TOPMOST, nx, ny, nw, nh, SWP_NOACTIVATE | SWP_SHOWWINDOW)

            dpi_scale = get_window_dpi_scale(h)
            self._logical_width = int(round(nw / dpi_scale))
            self.update_underlay_backdrop(custom_rect=(nx, ny, nw, nh))
            if self._win_ref and self._page_loaded:
                self._win_ref.evaluate_js("window.syncAutoHeightAndAlignment && window.syncAutoHeightAndAlignment()")
        except Exception:
            pass

    def _bind_window(self, win):
        self._win_ref = win

    def _get_hwnd(self):
        if self._hwnd and user32.IsWindow(self._hwnd):
            return self._hwnd
        self._hwnd = user32.FindWindowW(None, "Thefen Desktop Lyric Host")
        return self._hwnd

    def _set_passthrough(self, passthrough: bool):
        h = self._get_hwnd()
        if not h:
            return
        apply_hwnd_layered_transparency(h, passthrough)
        user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | self._safe_show_flag())

    def enforce_horizontal_center(self):
        h = self._get_hwnd()
        if not h:
            return
        r = RECT()
        if not user32.GetWindowRect(h, ctypes.byref(r)):
            return
        mon_l, _, mon_r, _ = get_monitor_bounds_for_hwnd(h)
        mon_w = max(200, mon_r - mon_l)
        cur_w = r.right - r.left
        cur_h = r.bottom - r.top
        target_x = mon_l + (mon_w - cur_w) // 2
        if abs(target_x - r.left) >= 1:
            user32.SetWindowPos(
                h, HWND_TOPMOST,
                int(target_x), int(r.top), int(cur_w), int(cur_h),
                SWP_NOACTIVATE | self._safe_show_flag()
            )
            self.update_underlay_backdrop(custom_rect=(target_x, r.top, cur_w, cur_h))

    def sync_bg_style(self, show_bg: bool, bg_opacity: int):
        self._show_bg = bool(show_bg)
        self._bg_opacity = max(0, min(100, int(bg_opacity)))
        self.update_underlay_backdrop(force_sync_rect=True)
        return True

    def sync_extra_modes(self, center_lock_x: bool, smart_invert: bool):
        self._center_lock_x = bool(center_lock_x)
        self._smart_invert_enabled = bool(smart_invert)
        if self._center_lock_x:
            self.enforce_horizontal_center()
        if not self._smart_invert_enabled and self._is_smart_inverted:
            self._is_smart_inverted = False
            self._pending_invert_target = None
            self._pending_invert_count = 0
            if self._win_ref:
                try:
                    self._win_ref.evaluate_js("window.setSmartInvertState && window.setSmartInvertState(false)")
                except Exception:
                    pass
        return True

    def update_underlay_backdrop(self, force_sync_rect: bool = False, custom_rect: tuple = None):
        # 冗余底板已彻底移除，由 desktop.html 内置 #desktop-container.has-bg 原生渲染
        pass

    def sync_hit_zones(self, payload_json: str):
        try:
            data = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
            if isinstance(data, dict):
                if "isLocked" in data:
                    self._is_locked = bool(data["isLocked"])
                if "showUnlockPill" in data:
                    self._show_unlock_pill = bool(data["showUnlockPill"])
                if "centerLockX" in data:
                    self._center_lock_x = bool(data["centerLockX"])
                if "smartInvert" in data:
                    self._smart_invert_enabled = bool(data["smartInvert"])
                if data.get("ww"):
                    self._client_css_w = float(data["ww"])
                if isinstance(data.get("buttons"), dict):
                    self._btn_rects = data["buttons"]
                if "showControls" in data:
                    self._show_controls = bool(data["showControls"])
                if "controlsCount" in data:
                    self._controls_count = str(data["controlsCount"])
                if "ctrlScale" in data:
                    self._ctrl_scale = float(data["ctrlScale"])
                if "ctrlGap" in data:
                    self._ctrl_gap = float(data["ctrlGap"])
                if "topMargin" in data:
                    self._top_margin = float(data["topMargin"])

                if data.get("minCssWidth"):
                    self._min_css_w = max(320.0, float(data["minCssWidth"]))
                    h = self._get_hwnd()
                    if h and not self._interacting:
                        dpi_scale = get_window_dpi_scale(h)
                        min_phys_w = int(round(self._min_css_w * dpi_scale))
                        r = RECT()
                        if user32.GetWindowRect(h, ctypes.byref(r)):
                            cur_w = r.right - r.left
                            cur_h = r.bottom - r.top
                            if cur_w < min_phys_w:
                                if self._center_lock_x:
                                    mon_l, _, mon_r, _ = get_monitor_bounds_for_hwnd(h)
                                    new_left = mon_l + ((mon_r - mon_l) - min_phys_w) // 2
                                else:
                                    cx = (r.left + r.right) // 2
                                    new_left = cx - min_phys_w // 2
                                self._logical_width = int(round(self._min_css_w))
                                user32.SetWindowPos(
                                    h, HWND_TOPMOST,
                                    int(new_left), int(r.top), int(min_phys_w), int(cur_h),
                                    SWP_NOACTIVATE | SWP_SHOWWINDOW
                                )
                                self.update_underlay_backdrop(custom_rect=(new_left, r.top, min_phys_w, cur_h))
                            elif self._center_lock_x:
                                self.enforce_horizontal_center()
        except Exception:
            pass
        return True

    def _get_fallback_btn_rects(self, css_w: float) -> dict:
        s = self._ctrl_scale
        top_m = self._top_margin
        gap = self._ctrl_gap
        rects = {}

        close_sz = 30.0 * s
        rects["dt-close-btn"] = {
            "l": css_w - 14.0 - close_sz,
            "t": top_m,
            "r": css_w - 14.0,
            "b": top_m + close_sz
        }

        play_w = 38.0 * s
        btn_w = 34.0 * s
        cy = top_m + play_w * 0.5

        rects["dt-top-center-lock"] = {
            "l": css_w * 0.5 - btn_w * 0.5,
            "t": cy - btn_w * 0.5,
            "r": css_w * 0.5 + btn_w * 0.5,
            "b": cy + btn_w * 0.5
        }

        if not self._show_controls:
            return rects

        items = [
            ("dt-btn-lock", btn_w),
            ("dt-btn-prev", btn_w),
            ("dt-btn-toggle", play_w),
            ("dt-btn-next", btn_w),
        ]
        if self._controls_count != "basic":
            items.append(("dt-btn-repeat", btn_w))

        total_w = sum(w for _, w in items) + gap * (len(items) - 1)
        cur_x = (css_w - total_w) * 0.5
        for bid, w in items:
            rects[bid] = {
                "l": cur_x,
                "t": cy - w * 0.5,
                "r": cur_x + w,
                "b": cy + w * 0.5
            }
            cur_x += w + gap

        return rects

    def hit_test_css_point(self, css_x: float, css_y: float, css_w: float) -> str:
        rects = self._btn_rects if self._btn_rects else self._get_fallback_btn_rects(css_w)
        pad = 4.0

        if self._is_locked:
            if self._show_unlock_pill:
                ur = rects.get("dt-top-center-lock") or self._get_fallback_btn_rects(css_w).get("dt-top-center-lock")
                if ur and (ur["l"] - pad <= css_x <= ur["r"] + pad) and (ur["t"] - pad <= css_y <= ur["b"] + pad):
                    return "dt-top-center-lock"
            return ""

        for bid in ("dt-close-btn", "dt-btn-lock", "dt-btn-prev", "dt-btn-toggle", "dt-btn-next", "dt-btn-repeat"):
            br = rects.get(bid)
            if br and (br["l"] - pad <= css_x <= br["r"] + pad) and (br["t"] - pad <= css_y <= br["b"] + pad):
                return bid

        if css_x <= 20.0:
            return "resize-l"
        if css_x >= css_w - 20.0:
            return "resize-r"

        return "drag"

    def handle_ll_mouse_down(self, pt_x: int, pt_y: int) -> bool:
        if self._interacting:
            return False
        h = self._get_hwnd()
        if not h:
            return False
        r = RECT()
        if not user32.GetWindowRect(h, ctypes.byref(r)):
            return False
        if not (r.left <= pt_x <= r.right and r.top <= pt_y <= r.bottom):
            return False

        dpi_scale = get_window_dpi_scale(h)
        phys_w = max(1, r.right - r.left)
        css_w = phys_w / dpi_scale
        css_x = (pt_x - r.left) / dpi_scale
        css_y = (pt_y - r.top) / dpi_scale

        hit = self.hit_test_css_point(css_x, css_y, css_w)
        if not hit:
            return False

        if self._is_locked and hit != "dt-top-center-lock":
            return False

        self._hook_lbutton_down = True

        if hit == "resize-l":
            self.start_resize_width("l", pt_x, pt_y)
            return True
        if hit == "resize-r":
            self.start_resize_width("r", pt_x, pt_y)
            return True
        if hit == "drag":
            self.start_drag(pt_x, pt_y)
            return True

        def _fire_btn():
            try:
                if self._win_ref:
                    self._win_ref.evaluate_js(f"window.triggerNativeButtonClick && window.triggerNativeButtonClick('{hit}')")
            except Exception:
                pass

        threading.Thread(target=_fire_btn, daemon=True).start()
        return True

    def auto_adjust_height(self, logical_content_h: int):
        if self._interacting:
            return False
        h = self._get_hwnd()
        if not h:
            return False
        self._logical_height = max(72, min(480, int(logical_content_h)))
        dpi_scale = get_window_dpi_scale(h)
        target_phys_h = int(round(self._logical_height * dpi_scale))
        min_phys_w = int(round(max(320.0, self._min_css_w) * dpi_scale))

        r = RECT()
        if user32.GetWindowRect(h, ctypes.byref(r)):
            cur_phys_w = max(min_phys_w, r.right - r.left)
            cur_phys_h = r.bottom - r.top
            self._logical_width = int(round(cur_phys_w / dpi_scale))
            target_left = r.left
            if self._center_lock_x:
                mon_l, _, mon_r, _ = get_monitor_bounds_for_hwnd(h)
                target_left = mon_l + ((mon_r - mon_l) - cur_phys_w) // 2

            if abs(target_phys_h - cur_phys_h) >= 2 or (r.right - r.left) < min_phys_w or abs(target_left - r.left) >= 1:
                user32.SetWindowPos(
                    h, HWND_TOPMOST,
                    int(target_left), int(r.top), int(cur_phys_w), int(target_phys_h),
                    SWP_NOACTIVATE | self._safe_show_flag()
                )
                self.update_underlay_backdrop(custom_rect=(target_left, r.top, cur_phys_w, target_phys_h))
        return True

    def start_drag(self, init_x: int = None, init_y: int = None):
        if self._is_locked or self._interacting:
            return False
        h = self._get_hwnd()
        if not h:
            return False

        self._interacting = True
        self._hook_lbutton_down = True

        def _drag_loop():
            try:
                start_pt = POINT2()
                if init_x is not None and init_y is not None:
                    start_pt.x, start_pt.y = int(init_x), int(init_y)
                else:
                    user32.GetCursorPos(ctypes.byref(start_pt))

                start_rect = RECT()
                user32.GetWindowRect(h, ctypes.byref(start_rect))
                start_dpi = get_window_dpi_scale(h)
                base_log_w = max(self._min_css_w, (start_rect.right - start_rect.left) / start_dpi)
                base_log_h = max(72.0, float(self._logical_height))

                while (not self._is_locked) and (self._hook_lbutton_down or ((user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) != 0)):
                    cur_pt = POINT2()
                    if user32.GetCursorPos(ctypes.byref(cur_pt)):
                        cur_dpi = get_window_dpi_scale(h)
                        phys_w = int(round(base_log_w * cur_dpi))
                        phys_h = int(round(base_log_h * cur_dpi))
                        ny = start_rect.top + (cur_pt.y - start_pt.y)
                        if self._center_lock_x:
                            mon_l, _, mon_r, _ = get_monitor_bounds_for_hwnd(h)
                            nx = mon_l + ((mon_r - mon_l) - phys_w) // 2
                        else:
                            nx = start_rect.left + (cur_pt.x - start_pt.x)

                        user32.SetWindowPos(
                            h, HWND_TOPMOST,
                            int(nx), int(ny), int(phys_w), int(phys_h),
                            SWP_NOACTIVATE | SWP_SHOWWINDOW
                        )
                        self.update_underlay_backdrop(custom_rect=(nx, ny, phys_w, phys_h))
                    time.sleep(0.005)
            finally:
                self._interacting = False
                self.save_window_rect()
                self.update_underlay_backdrop(force_sync_rect=True)
                if self._win_ref:
                    try:
                        self._win_ref.evaluate_js("window.syncAutoHeightAndAlignment && window.syncAutoHeightAndAlignment()")
                    except Exception:
                        pass

        threading.Thread(target=_drag_loop, daemon=True).start()
        return True

    def start_resize_width(self, side: str = "r", init_x: int = None, init_y: int = None):
        if self._is_locked or self._interacting:
            return False
        h = self._get_hwnd()
        if not h:
            return False

        self._interacting = True
        self._hook_lbutton_down = True

        def _resize_loop():
            try:
                start_pt = POINT2()
                if init_x is not None and init_y is not None:
                    start_pt.x, start_pt.y = int(init_x), int(init_y)
                else:
                    user32.GetCursorPos(ctypes.byref(start_pt))

                sr = RECT()
                user32.GetWindowRect(h, ctypes.byref(sr))
                start_w = sr.right - sr.left
                dpi_scale = get_window_dpi_scale(h)
                min_w = int(round(max(320.0, self._min_css_w) * dpi_scale))
                fixed_h = int(round(self._logical_height * dpi_scale))

                while (not self._is_locked) and (self._hook_lbutton_down or ((user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) != 0)):
                    cur_pt = POINT2()
                    if user32.GetCursorPos(ctypes.byref(cur_pt)):
                        dx = cur_pt.x - start_pt.x
                        if self._center_lock_x:
                            mon_l, _, mon_r, _ = get_monitor_bounds_for_hwnd(h)
                            mon_w = max(400, mon_r - mon_l)
                            delta_w = (-dx * 2) if side == "l" else (dx * 2)
                            new_w = max(min_w, min(mon_w - 20, start_w + delta_w))
                            left = mon_l + (mon_w - new_w) // 2
                        else:
                            left, right = sr.left, sr.right
                            if side == "l":
                                left = min(right - min_w, sr.left + dx)
                            else:
                                right = max(left + min_w, sr.right + dx)
                            new_w = right - left

                        self._logical_width = int(round(new_w / dpi_scale))
                        user32.SetWindowPos(
                            h, HWND_TOPMOST,
                            int(left), int(sr.top), int(new_w), int(fixed_h),
                            SWP_NOACTIVATE | SWP_SHOWWINDOW
                        )
                        self.update_underlay_backdrop(custom_rect=(left, sr.top, new_w, fixed_h))
                    time.sleep(0.005)
            finally:
                self._interacting = False
                self.save_window_rect()
                self.update_underlay_backdrop(force_sync_rect=True)
                if self._win_ref:
                    try:
                        self._win_ref.evaluate_js("window.syncAutoHeightAndAlignment && window.syncAutoHeightAndAlignment()")
                    except Exception:
                        pass

        threading.Thread(target=_resize_loop, daemon=True).start()
        return True

    def set_locked(self, locked: bool, show_pill: bool = True):
        self._is_locked = bool(locked)
        self._show_unlock_pill = bool(show_pill)
        self._set_passthrough(self._is_locked)
        self.update_underlay_backdrop(force_sync_rect=True)
        return True

    def close_process(self):
        try:
            self.save_window_rect()
            if os.path.isfile(CONFIG_FILE):
                with open(CONFIG_FILE, "r", encoding="utf-8") as _f:
                    _cfg = json.load(_f)
                _s = _cfg.get("settings", _cfg)
                if isinstance(_s, dict):
                    _s["dtEnabled"] = False
                with open(CONFIG_FILE, "w", encoding="utf-8") as _wf:
                    json.dump(_cfg, _wf, ensure_ascii=False, indent=2)
        except Exception:
            pass
        cleanup_desktop_process()
        h = self._get_hwnd()
        if h:
            try: user32.ShowWindow(h, SW_HIDE)
            except Exception: pass
        os._exit(0)

def cleanup_desktop_process():
    """彻底卸载低级鼠标钩子，避免关闭窗口时引发全局鼠标卡顿"""
    global _GLOBAL_MOUSE_HOOK_HANDLE
    try:
        if _GLOBAL_MOUSE_HOOK_HANDLE:
            user32.UnhookWindowsHookEx(_GLOBAL_MOUSE_HOOK_HANDLE)
            _GLOBAL_MOUSE_HOOK_HANDLE = None
    except Exception:
        pass

_GLOBAL_MOUSE_HOOK_PROC = None
_GLOBAL_MOUSE_HOOK_HANDLE = None
_SWALLOWED_LBUTTONDOWN = False

def start_low_level_mouse_hook_thread(api: DesktopLyricAPI):
    def _hook_thread():
        global _GLOBAL_MOUSE_HOOK_PROC, _GLOBAL_MOUSE_HOOK_HANDLE, _SWALLOWED_LBUTTONDOWN

        def _ll_mouse_cb(nCode, wParam, lParam):
            global _SWALLOWED_LBUTTONDOWN
            try:
                if nCode >= 0:
                    if wParam == WM_LBUTTONDOWN and lParam:
                        ms = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                        if api.handle_ll_mouse_down(ms.pt.x, ms.pt.y):
                            _SWALLOWED_LBUTTONDOWN = True
                            return 1
                    elif wParam == WM_LBUTTONUP:
                        api._hook_lbutton_down = False
                        if _SWALLOWED_LBUTTONDOWN:
                            _SWALLOWED_LBUTTONDOWN = False
                            return 1
            except Exception:
                pass
            return user32.CallNextHookEx(_GLOBAL_MOUSE_HOOK_HANDLE, nCode, wParam, lParam)

        _GLOBAL_MOUSE_HOOK_PROC = HOOKPROC(_ll_mouse_cb)
        _GLOBAL_MOUSE_HOOK_HANDLE = user32.SetWindowsHookExW(WH_MOUSE_LL, _GLOBAL_MOUSE_HOOK_PROC, None, 0)

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=_hook_thread, daemon=True).start()

def desktop_topmost_and_hover_loop(api: DesktopLyricAPI):
    time.sleep(0.05)
    for idx in range(8):
        apply_desktop_clean_transparency(api, api._win_ref, hide_from_taskbar_once=(idx == 0))
        time.sleep(0.1)

    api.restore_window_rect()
    tick = 0
    last_hover_target = ""
    while True:
        try:
            if not api._page_loaded:
                time.sleep(0.05)
                continue
            api.sync_from_disk_config()
            h = api._get_hwnd()
            if h:
                if tick % 20 == 0 and not api._interacting:
                    apply_hwnd_layered_transparency(h, api._is_locked if not getattr(api, "_unlock_hovering", False) else False)
                    if api._center_lock_x:
                        api.enforce_horizontal_center()
                    else:
                        user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
                    # user32.BringWindowToTop(h) - removed to avoid stealing focus/activating window
                    api.update_underlay_backdrop(force_sync_rect=True)

                # 周期性校准 WinForms 底色与 WebView2 透明度，防御 DWM 重启与任务管理器变更导致的背景变灰
                if tick % 25 == 0 and api._win_ref and not api._interacting:
                    apply_desktop_clean_transparency(api, api._win_ref, False)

                pt = POINT2()
                r = RECT()
                if user32.GetCursorPos(ctypes.byref(pt)) and user32.GetWindowRect(h, ctypes.byref(r)):
                    # 每 0.1 秒（tick % 3 == 0）采样一次背景亮度并即时切换
                    if (
                        tick % 3 == 0
                        and api._smart_invert_enabled
                        and (not api._mouse_inside)
                        and (not api._interacting)
                    ):
                        bright_ratio = sample_region_bright_ratio(r)
                        want_inv = api._is_smart_inverted
                        if not api._is_smart_inverted and bright_ratio >= 0.62:
                            want_inv = True
                        elif api._is_smart_inverted and bright_ratio < 0.36:
                            want_inv = False

                        if want_inv != api._is_smart_inverted:
                            api._is_smart_inverted = want_inv
                            if api._win_ref:
                                js_inv = "true" if want_inv else "false"
                                api._win_ref.evaluate_js(f"window.setSmartInvertState && window.setSmartInvertState({js_inv})")

                    in_win = (r.left <= pt.x <= r.right) and (r.top <= pt.y <= r.bottom)
                    if in_win != api._mouse_inside:
                        api._mouse_inside = in_win
                        api.update_underlay_backdrop(force_sync_rect=True)
                        if api._win_ref:
                            js_in = "true" if in_win else "false"
                            api._win_ref.evaluate_js(f"window.setMouseInside && window.setMouseInside({js_in})")

                    if in_win and not api._is_locked and not api._interacting:
                        dpi_s = get_window_dpi_scale(h)
                        css_w = max(1.0, (r.right - r.left) / dpi_s)
                        css_x = (pt.x - r.left) / dpi_s
                        css_y = (pt.y - r.top) / dpi_s
                        hover_target = api.hit_test_css_point(css_x, css_y, css_w)
                        if hover_target != last_hover_target:
                            last_hover_target = hover_target
                            if api._win_ref:
                                api._win_ref.evaluate_js(f"window.setNativeHoverTarget && window.setNativeHoverTarget('{hover_target}')")
                    else:
                        if last_hover_target != "" and not api._is_locked:
                            last_hover_target = ""
                            if api._win_ref:
                                api._win_ref.evaluate_js("window.setNativeHoverTarget && window.setNativeHoverTarget('')")

                    if api._is_locked:
                        if not api._show_unlock_pill:
                            if api._unlock_hovering:
                                api._unlock_hovering = False
                            api._set_passthrough(True)
                        else:
                            dpi_s = get_window_dpi_scale(h)
                            css_w = max(1.0, (r.right - r.left) / dpi_s)
                            css_x = (pt.x - r.left) / dpi_s
                            css_y = (pt.y - r.top) / dpi_s
                            cx = (r.left + r.right) // 2
                            pad_x = int(28 * dpi_s)
                            pad_y = int((api._top_margin + 42) * dpi_s)
                            in_unlock = (cx - pad_x <= pt.x <= cx + pad_x) and (r.top <= pt.y <= r.top + pad_y)
                            on_btn = (api.hit_test_css_point(css_x, css_y, css_w) == "dt-top-center-lock")
                            if in_unlock != api._unlock_hovering:
                                api._unlock_hovering = in_unlock
                                api._set_passthrough(not in_unlock)
                                if api._win_ref:
                                    js_bool = "true" if in_unlock else "false"
                                    api._win_ref.evaluate_js(f"window.setUnlockBtnHover && window.setUnlockBtnHover({js_bool})")
                            if api._win_ref:
                                tgt_str = "dt-top-center-lock" if on_btn else ""
                                if tgt_str != last_hover_target:
                                    last_hover_target = tgt_str
                                    api._win_ref.evaluate_js(f"window.setNativeHoverTarget && window.setNativeHoverTarget('{tgt_str}')")
                    else:
                        if api._unlock_hovering:
                            api._unlock_hovering = False
            tick += 1
        except Exception:
            pass
        time.sleep(0.035)

if __name__ == "__main__":
    start_parent_watchdog()
    html_path = get_resource_path("desktop.html")
    api = DesktopLyricAPI()

    desktop_win = webview.create_window(
        title="Thefen Desktop Lyric Host",
        url=html_path,
        js_api=api,
        x=260, y=520, width=760, height=175,
        min_size=(320, 72),
        resizable=True, frameless=True, transparent=True, on_top=True,
        background_color="#000000"
    )
    api._bind_window(desktop_win)
    def _on_dt_loaded():
        api._page_loaded = True
        apply_desktop_clean_transparency(api, desktop_win, True)
    desktop_win.events.loaded += _on_dt_loaded
    desktop_win.events.closing += lambda: api.close_process()
    start_low_level_mouse_hook_thread(api)
    threading.Thread(target=desktop_topmost_and_hover_loop, args=(api,), daemon=True).start()
    webview.start(debug=False)