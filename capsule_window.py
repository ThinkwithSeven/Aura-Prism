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

def _acquire_capsule_singleton():
    mutex = kernel32.CreateMutexW(None, True, "Local\\AuraPrism_Capsule_Mutex_v10")
    if kernel32.GetLastError() != ERROR_ALREADY_EXISTS:
        return mutex, True
    deadline = time.time() + 0.45
    while time.time() < deadline:
        r = kernel32.WaitForSingleObject(mutex, 100)
        if r in (WAIT_OBJECT_0, WAIT_ABANDONED):
            return mutex, True
    return mutex, False

_CAP_MUTEX, _CAP_ACQUIRED = _acquire_capsule_singleton()
if not _CAP_ACQUIRED:
    hwnd = user32.FindWindowW(None, "Aura Prism Capsule Host") or user32.FindWindowW(None, "Thefen Capsule Host")
    if hwnd:
        user32.ShowWindow(hwnd, 5)
        user32.SetForegroundWindow(hwnd)
    os._exit(0)

def get_exe_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

EXE_BASE_DIR = get_exe_dir()
if getattr(sys, "frozen", False):
    os.chdir(EXE_BASE_DIR)

APP_DATA_DIR = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism")
os.makedirs(APP_DATA_DIR, exist_ok=True)
CONFIG_FILE = os.path.join(APP_DATA_DIR, "player_config.json")
POS_MEMORY_FILE = os.path.join(APP_DATA_DIR, "capsule_rect_v10.json")

try:
    _legacy_app_data = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "ThefenMediaPlayer")
    _legacy_cfg = os.path.join(_legacy_app_data, "player_config.json")
    if not os.path.exists(CONFIG_FILE) and os.path.exists(_legacy_cfg):
        import shutil
        shutil.copy2(_legacy_cfg, CONFIG_FILE)
except Exception:
    pass

try:
    wv2_dir = os.path.join(APP_DATA_DIR, "webview_data_capsule")
    os.makedirs(wv2_dir, exist_ok=True)
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = wv2_dir
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
        "--ignore-gpu-blocklist --enable-gpu-rasterization --enable-accelerated-2d-canvas --use-angle=d3d11 --disable-background-timer-throttling --disable-backgrounding-occluded-windows --disable-renderer-backgrounding --disable-features=CalculateNativeWinOcclusion,IntensiveWakeupThrottling"
    )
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
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = wintypes.HWND(-1)
HWND_NOTOPMOST = wintypes.HWND(-2)
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200
SW_HIDE = 0
LWA_COLORKEY = 0x00000001
CHROMA_KEY_COLORREF = 0x00000000

VK_LBUTTON = 0x01
WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_COLOR_NONE = 0xFFFFFFFE

class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

class POINT2(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

class MARGINS(ctypes.Structure):
    _fields_ = [("cxLeftWidth", ctypes.c_int), ("cxRightWidth", ctypes.c_int), ("cyTopHeight", ctypes.c_int), ("cyBottomHeight", ctypes.c_int)]

class DWM_BLURBEHIND(ctypes.Structure):
    _fields_ = [("dwFlags", wintypes.DWORD), ("fEnable", wintypes.BOOL), ("hRgnBlur", wintypes.HANDLE), ("fTransitionOnMaximized", wintypes.BOOL)]

class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT2),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
user32.SetWindowRgn.restype = ctypes.c_int
gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT2)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_long

try:
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = ctypes.c_uint
except Exception:
    pass

def get_window_dpi_scale(hwnd: int) -> float:
    try:
        if hwnd and hasattr(user32, "GetDpiForWindow"):
            dpi = user32.GetDpiForWindow(hwnd)
            if dpi >= 72:
                return float(dpi) / 96.0
    except Exception:
        pass
    return 1.0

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

def get_resource_path(rel_path: str) -> str:
    p_exe = os.path.join(EXE_BASE_DIR, rel_path)
    if os.path.isfile(p_exe):
        return p_exe
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        p = os.path.join(sys._MEIPASS, rel_path)
        if os.path.isfile(p):
            try:
                dest = os.path.join(APP_DATA_DIR, rel_path)
                import shutil
                if not os.path.isfile(dest) or os.path.getsize(dest) != os.path.getsize(p):
                    shutil.copy2(p, dest)
                return dest
            except Exception:
                return p
    p_appdata = os.path.join(APP_DATA_DIR, rel_path)
    if os.path.isfile(p_appdata):
        return p_appdata
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)

def get_windows_accent_color() -> str:
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM")
        color, _ = winreg.QueryValueEx(key, "AccentColor")
        winreg.CloseKey(key)
        r = color & 0xFF
        g = (color >> 8) & 0xFF
        b = (color >> 16) & 0xFF
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        pass
    return "#52b7e8"

def write_bootstrap_config(cfg: dict):
    try:
        accent_mode = cfg.get("settingsAccentMode", "system")
        if accent_mode == "custom" and cfg.get("settingsCustomAccent"):
            target_accent = cfg["settingsCustomAccent"]
        else:
            target_accent = get_windows_accent_color()

        clean_hex = target_accent.lstrip("#")
        if len(clean_hex) == 3:
            clean_hex = "".join(c * 2 for c in clean_hex)
        r = int(clean_hex[0:2], 16) if len(clean_hex) >= 6 else 82
        g = int(clean_hex[2:4], 16) if len(clean_hex) >= 6 else 183
        b = int(clean_hex[4:6], 16) if len(clean_hex) >= 6 else 232

        boot_data = {
            "themeAccent": target_accent,
            "themeAccentRgb": f"{r}, {g}, {b}",
            "capsuleWidth": cfg.get("capsuleWidth", 320),
            "capsuleCoverSize": cfg.get("capsuleCoverSize", 52),
            "capsuleLocked": cfg.get("capsuleLocked", False),
            "capsuleDisplayMode": cfg.get("capsuleDisplayMode", "hover_switch"),
            "capsuleShowControlsWhenLocked": cfg.get("capsuleShowControlsWhenLocked", True),
            "settingsAccentMode": accent_mode,
            "settingsCustomAccent": cfg.get("settingsCustomAccent", "#52b7e8"),
        }
        js_code = f"window.__AURA_BOOTSTRAP_CONFIG__ = {json.dumps(boot_data, ensure_ascii=False)};\n"
        for folder in (EXE_BASE_DIR, APP_DATA_DIR):
            try:
                p = os.path.join(folder, "capsule_init.js")
                with open(p, "w", encoding="utf-8") as f:
                    f.write(js_code)
            except Exception:
                pass
    except Exception:
        pass

def start_parent_watchdog():
    parent_pid = 0
    for i, arg in enumerate(sys.argv):
        if arg == "--parent-pid" and i + 1 < len(sys.argv):
            try:
                parent_pid = int(sys.argv[i + 1])
            except ValueError:
                pass
            break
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
            time.sleep(0.4)
    threading.Thread(target=_watch, daemon=True).start()

def apply_clean_layered(hwnd: int, on_top: bool = True):
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        clean = (style & ~(WS_CAPTION | WS_THICKFRAME | WS_BORDER | WS_DLGFRAME | WS_SYSMENU)) | WS_POPUP | WS_VISIBLE
        if clean != style:
            user32.SetWindowLongW(hwnd, GWL_STYLE, clean)

        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        target_ex = (ex & ~WS_EX_TRANSPARENT & ~WS_EX_NOACTIVATE) | WS_EX_TOOLWINDOW | WS_EX_LAYERED
        if on_top:
            target_ex |= WS_EX_TOPMOST
        else:
            target_ex &= ~WS_EX_TOPMOST
        if target_ex != ex:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, target_ex)

        user32.SetLayeredWindowAttributes(hwnd, CHROMA_KEY_COLORREF, 255, LWA_COLORKEY)

        if dwmapi:
            none_c = ctypes.c_uint(DWMWA_COLOR_NONE)
            dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, ctypes.byref(none_c), ctypes.sizeof(none_c))
            pref = ctypes.c_uint(1)
            dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref))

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
        apply_capsule_round_rgn(hwnd)
    except Exception:
        pass

_LAST_CAPSULE_RGN_KEY = None

def apply_capsule_round_rgn(hwnd: int):
    global _LAST_CAPSULE_RGN_KEY
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        r = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return
        w = r.right - r.left
        h = r.bottom - r.top
        if w <= 0 or h <= 0:
            return
        dpi_s = get_window_dpi_scale(hwnd)
        d = max(16, int(round(32 * dpi_s)))
        key = (int(hwnd), w, h, d)
        if key == _LAST_CAPSULE_RGN_KEY:
            return
        hrgn = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, d, d)
        if hrgn:
            user32.SetWindowRgn(hwnd, hrgn, True)
            _LAST_CAPSULE_RGN_KEY = key
    except Exception:
        pass

def apply_capsule_clean_transparency(api_obj, win_obj, hide_from_taskbar_once: bool = False):
    h = api_obj.get_hwnd() if api_obj else 0
    if h:
        apply_clean_layered(h, api_obj._always_on_top if api_obj else True)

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
                            apply_capsule_clean_transparency(api_obj, win_obj, False)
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
                        want_top = bool(api_obj._always_on_top) if api_obj else True
                        if getattr(native_form, "TopMost", None) != want_top:
                            native_form.TopMost = want_top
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
                            ctrl.Dock = System.Windows.Forms.DockStyle.Fill
                            ctrl.BackColor = black_col
                            if hasattr(ctrl, "DefaultBackgroundColor"):
                                ctrl.DefaultBackgroundColor = trans_col
                            controller = getattr(ctrl, "CoreWebView2Controller", None)
                            if controller is not None and hasattr(controller, "DefaultBackgroundColor"):
                                controller.DefaultBackgroundColor = trans_col
                        hwnd_val = extract_hwnd_safe(native_form)
                        if hwnd_val and api_obj is not None:
                            api_obj._hwnd = hwnd_val
                            apply_clean_layered(hwnd_val, want_top)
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

class CapsuleHostAPI:
    def get_initial_config(self):
        s = {}
        try:
            if os.path.isfile(CONFIG_FILE):
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                s = dict(cfg.get("settings", cfg))
            if os.path.isfile(POS_MEMORY_FILE):
                with open(POS_MEMORY_FILE, "r", encoding="utf-8") as pf:
                    pos = json.load(pf)
                if "extra_w" in pos:
                    s["_savedExtraW"] = int(pos["extra_w"])
        except Exception:
            pass
        return s

    def __init__(self, init_w: int = 316, init_h: int = 70, init_extra_w: int = 0):
        self._win = None
        self._hwnd = None
        self._is_locked = False
        self._always_on_top = True
        self._mouse_inside = False
        self._interacting = False
        self._ll_is_down = False
        self._logical_width = init_w
        self._logical_height = init_h
        self._min_css_w = 240.0
        self._extra_w = max(0, int(init_extra_w))
        self._btn_rects = {}
        self._show_controls_locked = True
        self._display_mode = "hover_switch"

    def bind_window(self, win):
        self._win = win
        if getattr(win, "native", None):
            h = extract_hwnd_safe(win.native)
            if h and user32.IsWindow(h):
                self._hwnd = h

    def get_hwnd(self) -> int:
        if self._hwnd and user32.IsWindow(self._hwnd):
            return self._hwnd
        if self._win and getattr(self._win, "native", None):
            h = extract_hwnd_safe(self._win.native)
            if h and user32.IsWindow(h):
                self._hwnd = h
                return self._hwnd
        h = user32.FindWindowW(None, "Aura Prism Capsule Host") or user32.FindWindowW(None, "Thefen Capsule Host")
        if h and user32.IsWindow(h):
            self._hwnd = h
            return self._hwnd
        return 0

    def _sync_winforms_size(self, phys_w: int, phys_h: int):
        if not self._win or not getattr(self._win, "native", None):
            return
        try:
            import clr
            clr.AddReference("System.Drawing")
            clr.AddReference("System.Windows.Forms")
            import System.Drawing
            import System.Windows.Forms
            native_form = self._win.native
            def _do():
                try:
                    sz = System.Drawing.Size(int(phys_w), int(phys_h))
                    native_form.Size = sz
                    native_form.ClientSize = sz
                    for c in native_form.Controls:
                        c.Dock = System.Windows.Forms.DockStyle.Fill
                        c.Size = sz
                except Exception:
                    pass
            if getattr(native_form, "InvokeRequired", False):
                native_form.BeginInvoke(System.Windows.Forms.MethodInvoker(_do))
            else:
                _do()
        except Exception:
            pass

    def _is_mouse_pressed(self, from_hook: bool = False) -> bool:
        if from_hook:
            return self._ll_is_down
        return self._ll_is_down or ((user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) != 0)

    def report_capsule_layout(self, data: dict):
        if not data or not isinstance(data, dict):
            return False
        if "minWidth" in data:
            try:
                self._min_css_w = max(160.0, float(data["minWidth"]))
            except Exception:
                pass
        if "buttons" in data and isinstance(data["buttons"], dict):
            self._btn_rects = data["buttons"]
        if "isLocked" in data:
            self._is_locked = bool(data["isLocked"])
        if "showControlsLocked" in data:
            self._show_controls_locked = bool(data["showControlsLocked"])
        if "displayMode" in data:
            self._display_mode = str(data["displayMode"])
        return True

    def hit_test_point(self, css_x: float, css_y: float, css_w: float) -> str:
        # 1. 优先判定左侧宽度拉伸指示条手柄
        if not self._is_locked and css_x <= 22.0:
            return "resize-l"

        # 2. 判定可见交互按钮
        pad = 3.0
        for bid in ("btn-close", "btn-unlock-right", "btn-lock", "btn-prev", "btn-toggle", "btn-next", "btn-repeat"):
            rect = self._btn_rects.get(bid)
            if rect and isinstance(rect, dict):
                l = rect.get("l", 0) - pad
                r = rect.get("r", 0) + pad
                t = rect.get("t", 0) - pad
                b = rect.get("b", 0) + pad
                if l <= css_x <= r and t <= css_y <= b:
                    return bid

        # 3. 其余区域均为窗口整体拖拽（用户明确要求：右侧不能调整宽度，只能左侧指示条调整宽度）
        if not self._is_locked:
            return "drag"

        return ""

    def handle_ll_mouse_down(self, pt_x: int, pt_y: int) -> bool:
        if self._interacting:
            return False
        h = self.get_hwnd()
        if not h or not user32.IsWindowVisible(h):
            return False
        rc = RECT()
        if not user32.GetWindowRect(h, ctypes.byref(rc)):
            return False
        if not (rc.left <= pt_x <= rc.right and rc.top <= pt_y <= rc.bottom):
            return False

        self._ll_is_down = True
        dpi_s = get_window_dpi_scale(h)
        css_w = max(1.0, (rc.right - rc.left) / dpi_s)
        css_x = (pt_x - rc.left) / dpi_s
        css_y = (pt_y - rc.top) / dpi_s

        hit = self.hit_test_point(css_x, css_y, css_w)
        if not hit:
            self._ll_is_down = False
            return False

        if hit == "resize-l":
            self.start_resize_width("l", pt_x, pt_y, from_hook=True)
            return True

        if hit == "resize-r":
            # 右侧禁用调节宽度，退回拖动窗口
            self.start_drag(pt_x, pt_y, from_hook=True)
            return True

        if hit.startswith("btn-"):
            self.start_button_or_drag(hit, pt_x, pt_y)
            return True

        if hit == "drag":
            self.start_drag(pt_x, pt_y, from_hook=True)
            return True

        return True

    def start_button_or_drag(self, btn_id: str, init_x: int, init_y: int):
        def _worker():
            pt = POINT2()
            while self._ll_is_down:
                if user32.GetCursorPos(ctypes.byref(pt)):
                    if not self._is_locked and (abs(pt.x - init_x) > 5 or abs(pt.y - init_y) > 5):
                        self.start_drag(init_x, init_y, from_hook=True)
                        return
                time.sleep(0.008)
            try:
                if self._win:
                    self._win.evaluate_js(f"window.triggerCapsuleButton && window.triggerCapsuleButton('{btn_id}')")
            except Exception:
                pass
        threading.Thread(target=_worker, daemon=True).start()

    def set_always_on_top(self, on_top: bool):
        self._always_on_top = bool(on_top)
        h = self.get_hwnd()
        if h:
            apply_clean_layered(h, self._always_on_top)
            z_hwnd = HWND_TOPMOST if self._always_on_top else HWND_NOTOPMOST
            user32.SetWindowPos(h, z_hwnd, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
        return True

    def set_capsule_locked(self, locked: bool):
        self._is_locked = bool(locked)
        return True

    def start_drag(self, init_x: int = 0, init_y: int = 0, from_hook: bool = False):
        if self._is_locked or self._interacting:
            return False
        h = self.get_hwnd()
        if not h:
            return False

        rc0 = RECT()
        if not user32.GetWindowRect(h, ctypes.byref(rc0)):
            return False

        pt0 = POINT2(int(init_x), int(init_y))
        if init_x == 0 and init_y == 0:
            user32.GetCursorPos(ctypes.byref(pt0))

        self._interacting = True

        def _do_drag():
            try:
                z_hwnd = HWND_TOPMOST if self._always_on_top else HWND_NOTOPMOST
                pt = POINT2()
                last_x, last_y = rc0.left, rc0.top
                while self._is_mouse_pressed(from_hook):
                    if user32.GetCursorPos(ctypes.byref(pt)):
                        nx = rc0.left + (pt.x - pt0.x)
                        ny = rc0.top + (pt.y - pt0.y)
                        if nx != last_x or ny != last_y:
                            last_x, last_y = nx, ny
                            user32.SetWindowPos(
                                h, z_hwnd, int(nx), int(ny), 0, 0,
                                SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
                            )
                    time.sleep(0.007)
            finally:
                self._interacting = False
                self._save_position(save_width_to_config=False)

        threading.Thread(target=_do_drag, daemon=True).start()
        return True

    def start_resize_width(self, side: str, init_x: int = 0, init_y: int = 0, from_hook: bool = False):
        if self._is_locked or self._interacting:
            return False
        h = self.get_hwnd()
        if not h:
            return False

        rc0 = RECT()
        if not user32.GetWindowRect(h, ctypes.byref(rc0)):
            return False

        pt0 = POINT2(int(init_x), int(init_y))
        if init_x == 0 and init_y == 0:
            user32.GetCursorPos(ctypes.byref(pt0))

        self._interacting = True

        def _do_resize():
            try:
                dpi_s = get_window_dpi_scale(h)
                min_css = max(160.0, float(self._min_css_w))
                min_phys_w = int(round(min_css * dpi_s))
                max_phys_w = int(round(640 * dpi_s))
                init_w = rc0.right - rc0.left
                init_h = rc0.bottom - rc0.top
                z_hwnd = HWND_TOPMOST if self._always_on_top else HWND_NOTOPMOST
                pt = POINT2()
                last_w = init_w

                while self._is_mouse_pressed(from_hook):
                    if user32.GetCursorPos(ctypes.byref(pt)):
                        dx = pt.x - pt0.x
                        if side == "l":
                            new_w = max(min_phys_w, min(max_phys_w, init_w - dx))
                            new_left = rc0.right - new_w
                        else:
                            new_w = max(min_phys_w, min(max_phys_w, init_w + dx))
                            new_left = rc0.left

                        if new_w != last_w:
                            last_w = new_w
                            user32.SetWindowPos(
                                h, z_hwnd, int(new_left), int(rc0.top), int(new_w), int(init_h),
                                SWP_NOACTIVATE | SWP_NOOWNERZORDER
                            )
                            self._sync_winforms_size(new_w, init_h)
                    time.sleep(0.007)

                final_log_w = max(int(round(min_css)), int(round(last_w / dpi_s)))
                self._logical_width = final_log_w
                self._extra_w = max(0, int(round(final_log_w - min_css)))
                if self._win:
                    try:
                        self._win.evaluate_js(
                            f"window.onHostResizedWidth && window.onHostResizedWidth({final_log_w}, {self._extra_w})"
                        )
                    except Exception:
                        pass
            finally:
                self._interacting = False
                self._save_position(save_width_to_config=True)

        threading.Thread(target=_do_resize, daemon=True).start()
        return True

    def resize_window(self, w: int, h: int, min_w: int = 0):
        if self._interacting:
            return False
        try:
            if min_w and int(min_w) >= 160:
                self._min_css_w = float(min_w)
            hwnd = self.get_hwnd()
            min_bound = max(160, int(round(self._min_css_w)))
            target_log_w = max(min_bound, int(w))
            target_log_h = max(68, int(h))
            self._logical_width = target_log_w
            self._logical_height = target_log_h
            self._extra_w = max(0, target_log_w - min_bound)
            if hwnd and user32.IsWindow(hwnd):
                dpi_scale = get_window_dpi_scale(hwnd)
                phys_w = int(round(target_log_w * dpi_scale))
                phys_h = int(round(target_log_h * dpi_scale))
                rc = RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    z_hwnd = HWND_TOPMOST if self._always_on_top else HWND_NOTOPMOST
                    user32.SetWindowPos(
                        hwnd, z_hwnd, int(rc.left), int(rc.top), phys_w, phys_h,
                        SWP_NOACTIVATE | SWP_NOOWNERZORDER
                    )
                self._sync_winforms_size(phys_w, phys_h)
                self._save_position(save_width_to_config=False)
        except Exception:
            pass
        return True

    def _save_position(self, save_width_to_config: bool = False):
        h = self.get_hwnd()
        if h:
            rc = RECT()
            if user32.GetWindowRect(h, ctypes.byref(rc)):
                dpi_s = get_window_dpi_scale(h)
                log_w = int(round((rc.right - rc.left) / dpi_s))
                log_h = int(round((rc.bottom - rc.top) / dpi_s))
                self._logical_width = log_w
                self._logical_height = log_h
                try:
                    with open(POS_MEMORY_FILE, "w", encoding="utf-8") as wf:
                        json.dump({
                            "x": int(rc.left),
                            "y": int(rc.top),
                            "w": log_w,
                            "h": log_h,
                            "extra_w": int(self._extra_w)
                        }, wf)
                except Exception:
                    pass
                if save_width_to_config and os.path.isfile(CONFIG_FILE):
                    try:
                        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                            cfg = json.load(f)
                        s = cfg.get("settings", cfg)
                        s["capsuleWidth"] = log_w
                        with open(CONFIG_FILE, "w", encoding="utf-8") as wf:
                            json.dump(cfg, wf, ensure_ascii=False, indent=2)
                    except Exception:
                        pass

    def close_capsule(self):
        try:
            self._save_position()
            if os.path.isfile(CONFIG_FILE):
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                s = cfg.get("settings", cfg)
                s["capsuleEnabled"] = False
                with open(CONFIG_FILE, "w", encoding="utf-8") as wf:
                    json.dump(cfg, wf, ensure_ascii=False, indent=2)
        except Exception:
            pass
        cleanup_capsule_hook()
        h = self.get_hwnd()
        if h:
            try:
                user32.ShowWindow(h, SW_HIDE)
            except Exception:
                pass
        os._exit(0)

_GLOBAL_CAPSULE_HOOK_PROC = None
_GLOBAL_CAPSULE_HOOK_HANDLE = None
_SWALLOWED_CAPSULE_DOWN = False

def cleanup_capsule_hook():
    global _GLOBAL_CAPSULE_HOOK_HANDLE
    try:
        if _GLOBAL_CAPSULE_HOOK_HANDLE:
            user32.UnhookWindowsHookEx(_GLOBAL_CAPSULE_HOOK_HANDLE)
            _GLOBAL_CAPSULE_HOOK_HANDLE = None
    except Exception:
        pass

def start_low_level_mouse_hook_thread(api: CapsuleHostAPI):
    def _hook_thread():
        global _GLOBAL_CAPSULE_HOOK_PROC, _GLOBAL_CAPSULE_HOOK_HANDLE, _SWALLOWED_CAPSULE_DOWN

        def _ll_mouse_cb(nCode, wParam, lParam):
            global _SWALLOWED_CAPSULE_DOWN
            try:
                if nCode >= 0:
                    if wParam == WM_LBUTTONDOWN and lParam:
                        ms = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                        if api.handle_ll_mouse_down(ms.pt.x, ms.pt.y):
                            _SWALLOWED_CAPSULE_DOWN = True
                            return 1
                    elif wParam == WM_LBUTTONUP:
                        api._ll_is_down = False
                        if _SWALLOWED_CAPSULE_DOWN:
                            _SWALLOWED_CAPSULE_DOWN = False
                            return 1
            except Exception:
                pass
            return user32.CallNextHookEx(_GLOBAL_CAPSULE_HOOK_HANDLE, nCode, wParam, lParam)

        _GLOBAL_CAPSULE_HOOK_PROC = HOOKPROC(_ll_mouse_cb)
        _GLOBAL_CAPSULE_HOOK_HANDLE = user32.SetWindowsHookExW(WH_MOUSE_LL, _GLOBAL_CAPSULE_HOOK_PROC, None, 0)

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=_hook_thread, daemon=True).start()

def capsule_daemon_loop(api: CapsuleHostAPI):
    time.sleep(0.1)
    for idx in range(6):
        apply_capsule_clean_transparency(api, api._win, hide_from_taskbar_once=(idx == 0))
        time.sleep(0.1)

    last_cfg_mtime = 0.0
    if os.path.isfile(CONFIG_FILE):
        try:
            last_cfg_mtime = os.path.getmtime(CONFIG_FILE)
        except Exception:
            pass

    tick = 0
    last_pt_x, last_pt_y = -99999, -99999
    while True:
        sleep_sec = 0.035
        try:
            h = api.get_hwnd()
            if h and user32.IsWindow(h):
                if tick % 10 == 0:
                    apply_capsule_round_rgn(h)
                if tick % 50 == 0 and not api._interacting:
                    if api._always_on_top:
                        user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)

                # 周期性校准 WinForms 底色与 WebView2 透明度，防御 DWM 重启与任务管理器变更导致的背景变灰
                if tick % 40 == 0 and api._win and not api._interacting:
                    apply_capsule_clean_transparency(api, api._win, False)

                if tick % 3 == 0 and not api._interacting and os.path.isfile(CONFIG_FILE):
                    try:
                        mtime = os.path.getmtime(CONFIG_FILE)
                        if mtime > last_cfg_mtime:
                            last_cfg_mtime = mtime
                            with open(CONFIG_FILE, "r", encoding="utf-8") as cf:
                                cfg_data = json.load(cf)
                            s_dict = cfg_data.get("settings", cfg_data)
                            if isinstance(s_dict, dict):
                                if api._win:
                                    if s_dict.get("capsuleEnabled") is False:
                                        api.close_capsule()
                                    js_payload = json.dumps(s_dict, ensure_ascii=False)
                                    api._win.evaluate_js(f"window.applyCapsuleSettings && window.applyCapsuleSettings({js_payload}, false)")
                    except Exception:
                        pass

                pt = POINT2()
                r = RECT()
                if user32.GetCursorPos(ctypes.byref(pt)) and user32.GetWindowRect(h, ctypes.byref(r)):
                    in_win = (r.left <= pt.x <= r.right) and (r.top <= pt.y <= r.bottom)
                    if in_win:
                        sleep_sec = 0.016  # 鼠标在迷你控件内时以 60fps 追踪悬浮按钮
                        if (not api._mouse_inside) or (pt.x != last_pt_x) or (pt.y != last_pt_y):
                            api._mouse_inside = True
                            last_pt_x, last_pt_y = pt.x, pt.y
                            dpi_s = get_window_dpi_scale(h)
                            css_x = round((pt.x - r.left) / dpi_s, 1)
                            css_y = round((pt.y - r.top) / dpi_s, 1)
                            if api._win:
                                try:
                                    api._win.evaluate_js(
                                        f"window.setCapsuleHoverState && window.setCapsuleHoverState(true, {css_x}, {css_y})"
                                    )
                                except Exception:
                                    pass
                    elif api._mouse_inside:
                        api._mouse_inside = False
                        last_pt_x, last_pt_y = -99999, -99999
                        if api._win:
                            try:
                                api._win.evaluate_js(
                                    "window.setCapsuleHoverState && window.setCapsuleHoverState(false, -1, -1)"
                                )
                            except Exception:
                                pass
            tick += 1
        except Exception:
            pass
        time.sleep(sleep_sec)

def main():
    start_parent_watchdog()
    html_path = get_resource_path("capsule.html")

    init_x, init_y, init_w, init_h = 240, 160, 316, 70
    init_extra_w = 0
    if os.path.isfile(POS_MEMORY_FILE):
        try:
            with open(POS_MEMORY_FILE, "r", encoding="utf-8") as f:
                pos = json.load(f)
            if pos.get("x") is not None and pos.get("y") is not None:
                init_x = int(pos["x"])
                init_y = int(pos["y"])
                init_w = max(180, int(pos.get("w", init_w)))
                init_h = max(68, int(pos.get("h", 70)))
                init_extra_w = max(0, int(pos.get("extra_w", 0)))
        except Exception:
            pass

    cfg_s = {}
    try:
        if os.path.isfile(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg_d = json.load(f)
            cfg_s = cfg_d.get("settings", cfg_d)
    except Exception:
        pass

    write_bootstrap_config(cfg_s)

    api = CapsuleHostAPI(init_w=init_w, init_h=init_h, init_extra_w=init_extra_w)
    import pathlib
    resolved_url = pathlib.Path(html_path).resolve().as_uri() if os.path.exists(html_path) else html_path
    win = webview.create_window(
        title="Aura Prism Capsule Host",
        url=resolved_url,
        js_api=api,
        width=init_w,
        height=init_h,
        x=init_x,
        y=init_y,
        min_size=(160, 68),
        resizable=True,
        frameless=False,
        on_top=True,
        transparent=True,
        background_color="#000000"
    )
    api.bind_window(win)

    def _on_loaded():
        api._hwnd = api.get_hwnd()
        apply_capsule_clean_transparency(api, win, True)

    win.events.loaded += _on_loaded
    win.events.closing += lambda: api.close_capsule()
    start_low_level_mouse_hook_thread(api)
    threading.Thread(target=capsule_daemon_loop, args=(api,), daemon=True).start()
    webview.start(debug=False)

if __name__ == "__main__":
    main()