_LAST_UIA_CACHE = {}
_LAST_UIA_SCAN_TIME = 0.0
import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
import time
import winreg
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
ole32 = ctypes.windll.ole32
dwmapi = getattr(ctypes.windll, "dwmapi", None)
shcore = getattr(ctypes.windll, "shcore", None)

ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
MUTEX_ALL_ACCESS = 0x001F0001

# 单例锁：撞锁时改为等待旧实例真正退出后接管，不再立即自杀。
# 旧实现导致"第二次打开任务栏歌词打不开"——新进程在创建窗口前就 os._exit(0)，
# 父进程拿到的 Popen 句柄随即变成僵尸，FindWindowW 也找不到窗口，两端都以为没起来。
def _acquire_taskbar_singleton():
    mutex = kernel32.CreateMutexW(None, False, "Global\\ThefenMediaPlayer_TaskbarLyric_Mutex_v10")
    if kernel32.GetLastError() != ERROR_ALREADY_EXISTS:
        return mutex, True
    # 撞锁：打开旧实例持有的 mutex 句柄，等它随进程退出而释放
    existing = kernel32.OpenMutexW(MUTEX_ALL_ACCESS, False, "Global\\ThefenMediaPlayer_TaskbarLyric_Mutex_v10")
    deadline = time.time() + 0.5
    while time.time() < deadline:
        r = kernel32.WaitForSingleObject(existing, 100)
        if r in (WAIT_OBJECT_0, WAIT_ABANDONED):
            return mutex, True
    return mutex, False

_TB_MUTEX, _TB_ACQUIRED = _acquire_taskbar_singleton()
if not _TB_ACQUIRED:
    # 互斥锁已被占用，坚决退出，杜绝多实例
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

try:
    wv2_dir = os.path.join(APP_DATA_DIR, "webview_data_taskbar")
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
HWND_NOTOPMOST = wintypes.HWND(-2)
GW_HWNDPREV = 3
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_ASYNCWINDOWPOS = 0x4000
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
LWA_COLORKEY = 0x00000001
CHROMA_KEY_COLORREF = 0x00000000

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

class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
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
MONITORENUMPROC = ctypes.WINFUNCTYPE(
    ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), ctypes.c_ssize_t
)

user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, ctypes.c_ssize_t]
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT2)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
shell32 = ctypes.windll.shell32
try:
    shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    shell32.SHQueryUserNotificationState.restype = ctypes.c_long
except Exception:
    pass
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, ctypes.c_uint, ctypes.c_uint]
user32.GetMessageW.restype = wintypes.BOOL

try:
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = ctypes.c_uint
except Exception:
    pass

try:
    if shcore and hasattr(shcore, "GetDpiForMonitor"):
        shcore.GetDpiForMonitor.argtypes = [wintypes.HMONITOR, ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        shcore.GetDpiForMonitor.restype = ctypes.c_long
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

def get_monitor_dpi_scale(hmonitor: int = 0, fallback_hwnd: int = 0) -> float:
    """获取目标显示器（而非旧窗口所在显示器）的真实 DPI 缩放倍率。"""
    if hmonitor and shcore and hasattr(shcore, "GetDpiForMonitor"):
        try:
            dpi_x = ctypes.c_uint(96)
            dpi_y = ctypes.c_uint(96)
            if shcore.GetDpiForMonitor(wintypes.HMONITOR(int(hmonitor)), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
                if dpi_x.value >= 72:
                    return float(dpi_x.value) / 96.0
        except Exception:
            pass
    if fallback_hwnd:
        return get_window_dpi_scale(fallback_hwnd)
    return 1.0

def is_system_taskbar_centered() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced") as k:
            val, _ = winreg.QueryValueEx(k, "TaskbarAl")
            return int(val) == 1
    except Exception:
        return True

def is_windows_taskbar_light() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            val, _ = winreg.QueryValueEx(k, "SystemUsesLightTheme")
            return int(val) == 1
    except Exception:
        return False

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

# ================= 落地式 C# UIA 扫描 + WASAPI Loopback + 1024点 FFT 实时频谱引擎 =================
_SCANNER_CLASS = None
_SCANNER_INIT_TRIED = False
_UIA_CACHE = {"apps_left": 0, "apps_right": 0, "left_widgets_right": 0, "tray_left": 0, "ts": 0.0, "mon_left": None}
_MY_PID = os.getpid()

def get_taskbar_scanner_class():
    global _SCANNER_CLASS, _SCANNER_INIT_TRIED
    if _SCANNER_CLASS is not None:
        return _SCANNER_CLASS
    if _SCANNER_INIT_TRIED:
        return None
    _SCANNER_INIT_TRIED = True

    try:
        import clr
        import System
        from Microsoft.CSharp import CSharpCodeProvider
        from System.CodeDom.Compiler import CompilerParameters

        dll_path = os.path.join(APP_DATA_DIR, "ThefenTaskbarScanner_v18.dll")
        if not os.path.exists(dll_path):
            rt_dir = System.Runtime.InteropServices.RuntimeEnvironment.GetRuntimeDirectory()
            wpf_dir = os.path.join(rt_dir, "WPF")

            code = r"""
            using System;
            using System.Collections.Generic;
            using System.Runtime.InteropServices;
            using System.Text;
            using System.Threading;
            using System.Windows;
            using System.Windows.Automation;

            namespace ThefenTaskbarScannerNs {
                [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
                internal class MMDeviceEnumeratorComObj { }

                [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
                internal interface IMMDeviceEnumerator {
                    [PreserveSig] int EnumAudioEndpoints(int dataFlow, int dwStateMask, out IntPtr ppDevices);
                    [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppEndpoint);
                }

                [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
                internal interface IMMDevice {
                    [PreserveSig] int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
                    [PreserveSig] int OpenPropertyStore(int stgmAccess, out IntPtr ppProperties);
                    [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string ppstrId);
                }

                [ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
                internal interface IAudioClient {
                    [PreserveSig] int Initialize(int ShareMode, int StreamFlags, long hnsBufferDuration, long hnsPeriodicity, IntPtr pFormat, IntPtr AudioSessionGuid);
                    [PreserveSig] int GetBufferSize(out uint pNumBufferFrames);
                    [PreserveSig] int GetStreamLatency(out long phnsLatency);
                    [PreserveSig] int GetCurrentPadding(out uint pNumPaddingFrames);
                    [PreserveSig] int IsFormatSupported(int ShareMode, IntPtr pFormat, out IntPtr ppClosestMatch);
                    [PreserveSig] int GetMixFormat(out IntPtr ppDeviceFormat);
                    [PreserveSig] int GetDevicePeriod(out long phnsDefaultDevicePeriod, out long phnsMinimumDevicePeriod);
                    [PreserveSig] int Start();
                    [PreserveSig] int Stop();
                    [PreserveSig] int Reset();
                    [PreserveSig] int SetEventHandle(IntPtr eventHandle);
                    [PreserveSig] int GetService(ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
                }

                [ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
                internal interface IAudioCaptureClient {
                    [PreserveSig] int GetBuffer(out IntPtr ppData, out uint pNumFramesToRead, out uint pdwFlags, out ulong pu64DevicePosition, out ulong pu64QPCPosition);
                    [PreserveSig] int ReleaseBuffer(uint NumFramesRead);
                    [PreserveSig] int GetNextPacketSize(out uint pNumFramesInNextPacket);
                }

                public static class AudioLoopbackAnalyzer {
                    [DllImport("ole32.dll")]
                    private static extern int CoInitializeEx(IntPtr pvReserved, uint dwCoInit);

                    [DllImport("ole32.dll")]
                    private static extern void CoTaskMemFree(IntPtr pv);

                    private const int FFT_SIZE = 1024;
                    private static bool _started = false;
                    private static readonly object _initLock = new object();
                    private static volatile string _latestCsv = "SILENT";
                    private static volatile bool _forceReconnect = false;

                    public static void ForceReconnect() {
                        _forceReconnect = true;
                    }

                    private static float[] _ringL = new float[FFT_SIZE];
                    private static float[] _ringR = new float[FFT_SIZE];
                    private static int _ringWriteIdx = 0;
                    private static float[] _hannWindow = new float[FFT_SIZE];

                    static AudioLoopbackAnalyzer() {
                        for (int i = 0; i < FFT_SIZE; i++) {
                            _hannWindow[i] = (float)(0.5 * (1.0 - Math.Cos(2.0 * Math.PI * i / (FFT_SIZE - 1))));
                        }
                    }

                    public static void EnsureStarted() {
                        if (_started) return;
                        lock (_initLock) {
                            if (_started) return;
                            _started = true;
                            Thread th = new Thread(CaptureWorkerLoop);
                            th.IsBackground = true;
                            th.Start();
                        }
                    }

                    public static string GetLatestSpectrumCsv() {
                        EnsureStarted();
                        return _latestCsv;
                    }

                    private static void InPlaceFFT(float[] rex, float[] imx) {
                        int n = FFT_SIZE;
                        int j = 0;
                        for (int i = 0; i < n - 1; i++) {
                            if (i < j) {
                                float tr = rex[i]; rex[i] = rex[j]; rex[j] = tr;
                                float ti = imx[i]; imx[i] = imx[j]; imx[j] = ti;
                            }
                            int k = n >> 1;
                            while (k <= j) { j -= k; k >>= 1; }
                            j += k;
                        }
                        for (int len = 2; len <= n; len <<= 1) {
                            int half = len >> 1;
                            double ang = -2.0 * Math.PI / len;
                            float wlenR = (float)Math.Cos(ang);
                            float wlenI = (float)Math.Sin(ang);
                            for (int i = 0; i < n; i += len) {
                                float wR = 1.0f, wI = 0.0f;
                                for (int k = 0; k < half; k++) {
                                    int u = i + k;
                                    int v = i + k + half;
                                    float tR = rex[v] * wR - imx[v] * wI;
                                    float tI = rex[v] * wI + imx[v] * wR;
                                    rex[v] = rex[u] - tR;
                                    imx[v] = imx[u] - tI;
                                    rex[u] += tR;
                                    imx[u] += tI;
                                    float nextWR = wR * wlenR - wI * wlenI;
                                    wI = wR * wlenI + wI * wlenR;
                                    wR = nextWR;
                                }
                            }
                        }
                    }

                    private static void ComputeBands(int sampleRate, float[] rexL, float[] imxL, float[] rexR, float[] imxR, out string csvOut) {
                        float sumSq = 0f;
                        int rPos = _ringWriteIdx;
                        for (int i = 0; i < FFT_SIZE; i++) {
                            int idx = (rPos + i) & (FFT_SIZE - 1);
                            float sL = _ringL[idx];
                            float sR = _ringR[idx];
                            sumSq += (sL * sL + sR * sR) * 0.5f;
                            float w = _hannWindow[i];
                            rexL[i] = sL * w; imxL[i] = 0f;
                            rexR[i] = sR * w; imxR[i] = 0f;
                        }

                        float rms = (float)Math.Sqrt(sumSq / FFT_SIZE);
                        if (rms < 0.00002f) {
                            csvOut = "SILENT";
                            return;
                        }

                        InPlaceFFT(rexL, imxL);
                        InPlaceFFT(rexR, imxR);

                        int numBands = 32;
                        double minFreq = 42.0;
                        double maxFreq = Math.Min(15000.0, sampleRate * 0.45);
                        double logRatio = Math.Log(maxFreq / minFreq);
                        int halfFft = FFT_SIZE / 2;

                        StringBuilder sb = new StringBuilder(360);
                        for (int ch = 0; ch < 2; ch++) {
                            float[] rx = (ch == 0) ? rexL : rexR;
                            float[] ix = (ch == 0) ? imxL : imxR;

                            for (int b = 0; b < numBands; b++) {
                                double f0 = minFreq * Math.Exp(logRatio * b / numBands);
                                double f1 = minFreq * Math.Exp(logRatio * (b + 1) / numBands);
                                int bin0 = Math.Max(1, (int)Math.Floor(f0 * FFT_SIZE / sampleRate));
                                int bin1 = Math.Min(halfFft - 1, Math.Max(bin0, (int)Math.Ceiling(f1 * FFT_SIZE / sampleRate)));

                                float peakMag = 0f;
                                for (int k = bin0; k <= bin1; k++) {
                                    float mag = (float)Math.Sqrt(rx[k] * rx[k] + ix[k] * ix[k]) / (FFT_SIZE * 0.25f);
                                    if (mag > peakMag) peakMag = mag;
                                }

                                // 频率均衡补偿：避免低频过大掩盖人声与高频细节
                                double centerF = (f0 + f1) * 0.5;
                                float tilt = (float)Math.Pow(centerF / 120.0, 0.34);
                                float scaled = peakMag * tilt * 3.8f;

                                // 对数压缩为 0..1000 范围（与 Windhawk dB 映射一致）
                                float dbNorm = (float)(Math.Log10(1.0 + scaled * 28.0) / Math.Log10(29.0));
                                int val = Math.Max(0, Math.Min(1000, (int)Math.Round(dbNorm * 1000.0)));
                                sb.Append(val).Append(',');
                            }
                        }

                        int rmsInt = Math.Max(0, Math.Min(1000, (int)Math.Round(Math.Sqrt(Math.Min(1.0f, rms * 3.5f)) * 1000.0)));
                        sb.Append(rmsInt);
                        csvOut = sb.ToString();
                    }

                    private static void CaptureWorkerLoop() {
                        try { CoInitializeEx(IntPtr.Zero, 0); } catch {}

                        float[] rexL = new float[FFT_SIZE];
                        float[] imxL = new float[FFT_SIZE];
                        float[] rexR = new float[FFT_SIZE];
                        float[] imxR = new float[FFT_SIZE];

                        Guid iidAudioClient = new Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2");
                        Guid iidCaptureClient = new Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317");

                        while (true) {
                            IntPtr pwfx = IntPtr.Zero;
                            IAudioClient audioClient = null;
                            try {
                                IMMDeviceEnumerator enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumeratorComObj());
                                IMMDevice device = null;
                                // 优先获取多媒体渲染端点 (role=1 eMultimedia)，若无则回退控制台默认端点 (role=0 eConsole)
                                int usedRole = 1;
                                if (enumerator.GetDefaultAudioEndpoint(0, 1, out device) != 0 || device == null) {
                                    usedRole = 0;
                                    if (enumerator.GetDefaultAudioEndpoint(0, 0, out device) != 0 || device == null) {
                                        Thread.Sleep(800);
                                        continue;
                                    }
                                }

                                string boundId = "";
                                try { device.GetId(out boundId); } catch {}
                                _forceReconnect = false;

                                object clientObj = null;
                                if (device.Activate(ref iidAudioClient, 23, IntPtr.Zero, out clientObj) != 0 || clientObj == null) {
                                    Thread.Sleep(800);
                                    continue;
                                }
                                audioClient = (IAudioClient)clientObj;

                                if (audioClient.GetMixFormat(out pwfx) != 0 || pwfx == IntPtr.Zero) {
                                    Thread.Sleep(800);
                                    continue;
                                }

                                int tag = Marshal.ReadInt16(pwfx, 0);
                                int channels = Marshal.ReadInt16(pwfx, 2);
                                int sampleRate = Marshal.ReadInt32(pwfx, 4);
                                int blockAlign = Marshal.ReadInt16(pwfx, 12);
                                int bitsPerSample = Marshal.ReadInt16(pwfx, 14);
                                int cbSize = Marshal.ReadInt16(pwfx, 16);
                                bool isFloat = (tag == 3);
                                if (tag == -2 && cbSize >= 22) {
                                    byte[] guidBytes = new byte[16];
                                    Marshal.Copy(new IntPtr(pwfx.ToInt64() + 24), guidBytes, 0, 16);
                                    Guid subFormat = new Guid(guidBytes);
                                    if (subFormat == new Guid("00000003-0000-0010-8000-00aa00389b71")) isFloat = true;
                                }

                                // AUDCLNT_SHAREMODE_SHARED (0), AUDCLNT_STREAMFLAGS_LOOPBACK (0x00020000)
                                if (audioClient.Initialize(0, 0x00020000, 500000, 0, pwfx, IntPtr.Zero) != 0) {
                                    Thread.Sleep(800);
                                    continue;
                                }

                                object capObj = null;
                                if (audioClient.GetService(ref iidCaptureClient, out capObj) != 0 || capObj == null) {
                                    Thread.Sleep(800);
                                    continue;
                                }
                                IAudioCaptureClient captureClient = (IAudioCaptureClient)capObj;

                                if (audioClient.Start() != 0) {
                                    Thread.Sleep(800);
                                    continue;
                                }

                                int lastAudioTick = Environment.TickCount;
                                int sessionStartTick = Environment.TickCount;
                                int lastDevCheckTick = Environment.TickCount;

                                while (true) {
                                    if (_forceReconnect) {
                                        _forceReconnect = false;
                                        break;
                                    }
                                    uint packetSize = 0;
                                    int hr = captureClient.GetNextPacketSize(out packetSize);
                                    if (hr != 0) break;

                                    bool gotSound = false;
                                    while (packetSize > 0) {
                                        IntPtr pData = IntPtr.Zero;
                                        uint numFrames = 0;
                                        uint flags = 0;
                                        ulong devPos = 0, qpcPos = 0;

                                        hr = captureClient.GetBuffer(out pData, out numFrames, out flags, out devPos, out qpcPos);
                                        if (hr != 0) break;

                                        bool isSilent = (flags & 0x2) != 0;
                                        if (numFrames > 0) {
                                            if (isSilent || pData == IntPtr.Zero) {
                                                for (uint f = 0; f < numFrames; f++) {
                                                    _ringL[_ringWriteIdx] = 0f;
                                                    _ringR[_ringWriteIdx] = 0f;
                                                    _ringWriteIdx = (_ringWriteIdx + 1) & (FFT_SIZE - 1);
                                                }
                                            } else if (isFloat && bitsPerSample == 32 && channels >= 1) {
                                                int totalFloats = (int)(numFrames * (uint)channels);
                                                float[] temp = new float[totalFloats];
                                                Marshal.Copy(pData, temp, 0, totalFloats);
                                                for (uint f = 0; f < numFrames; f++) {
                                                    int baseIdx = (int)(f * (uint)channels);
                                                    float sL = temp[baseIdx];
                                                    float sR = (channels > 1) ? temp[baseIdx + 1] : sL;
                                                    if (Math.Abs(sL) > 0.00003f || Math.Abs(sR) > 0.00003f) gotSound = true;
                                                    _ringL[_ringWriteIdx] = sL;
                                                    _ringR[_ringWriteIdx] = sR;
                                                    _ringWriteIdx = (_ringWriteIdx + 1) & (FFT_SIZE - 1);
                                                }
                                            } else if (bitsPerSample == 16 && channels >= 1) {
                                                int totalShorts = (int)(numFrames * (uint)channels);
                                                short[] temp = new short[totalShorts];
                                                Marshal.Copy(pData, temp, 0, totalShorts);
                                                for (uint f = 0; f < numFrames; f++) {
                                                    int baseIdx = (int)(f * (uint)channels);
                                                    float sL = temp[baseIdx] / 32768.0f;
                                                    float sR = (channels > 1) ? (temp[baseIdx + 1] / 32768.0f) : sL;
                                                    if (Math.Abs(sL) > 0.00003f || Math.Abs(sR) > 0.00003f) gotSound = true;
                                                    _ringL[_ringWriteIdx] = sL;
                                                    _ringR[_ringWriteIdx] = sR;
                                                    _ringWriteIdx = (_ringWriteIdx + 1) & (FFT_SIZE - 1);
                                                }
                                            } else if (bitsPerSample == 24 && channels >= 1) {
                                                int totalBytes = (int)(numFrames * (uint)blockAlign);
                                                byte[] temp = new byte[totalBytes];
                                                Marshal.Copy(pData, temp, 0, totalBytes);
                                                int bytesPerSample = blockAlign / channels;
                                                for (uint f = 0; f < numFrames; f++) {
                                                    int baseByte = (int)(f * (uint)blockAlign);
                                                    int valL = (temp[baseByte] | (temp[baseByte + 1] << 8) | ((sbyte)temp[baseByte + 2] << 16));
                                                    float sL = valL / 8388608.0f;
                                                    float sR = sL;
                                                    if (channels > 1 && baseByte + bytesPerSample + 2 < totalBytes) {
                                                        int valR = (temp[baseByte + bytesPerSample] | (temp[baseByte + bytesPerSample + 1] << 8) | ((sbyte)temp[baseByte + bytesPerSample + 2] << 16));
                                                        sR = valR / 8388608.0f;
                                                    }
                                                    if (Math.Abs(sL) > 0.00003f || Math.Abs(sR) > 0.00003f) gotSound = true;
                                                    _ringL[_ringWriteIdx] = sL;
                                                    _ringR[_ringWriteIdx] = sR;
                                                    _ringWriteIdx = (_ringWriteIdx + 1) & (FFT_SIZE - 1);
                                                }
                                            } else if (bitsPerSample == 32 && !isFloat && channels >= 1) {
                                                int totalInts = (int)(numFrames * (uint)channels);
                                                int[] temp = new int[totalInts];
                                                Marshal.Copy(pData, temp, 0, totalInts);
                                                for (uint f = 0; f < numFrames; f++) {
                                                    int baseIdx = (int)(f * (uint)channels);
                                                    float sL = temp[baseIdx] / 2147483648.0f;
                                                    float sR = (channels > 1) ? (temp[baseIdx + 1] / 2147483648.0f) : sL;
                                                    if (Math.Abs(sL) > 0.00003f || Math.Abs(sR) > 0.00003f) gotSound = true;
                                                    _ringL[_ringWriteIdx] = sL;
                                                    _ringR[_ringWriteIdx] = sR;
                                                    _ringWriteIdx = (_ringWriteIdx + 1) & (FFT_SIZE - 1);
                                                }
                                            }
                                        }

                                        captureClient.ReleaseBuffer(numFrames);
                                        if (captureClient.GetNextPacketSize(out packetSize) != 0) break;
                                    }

                                    int nowTick = Environment.TickCount;
                                    if (gotSound) {
                                        lastAudioTick = nowTick;
                                    } else if (nowTick - lastAudioTick > 55) {
                                        // 暂停或无音频输出超过 55ms 时快速衰减环形缓冲区，使频谱平滑归零
                                        for (int i = 0; i < FFT_SIZE; i++) {
                                            _ringL[i] *= 0.65f;
                                            _ringR[i] *= 0.65f;
                                        }
                                    }

                                    string csv;
                                    ComputeBands(sampleRate, rexL, imxL, rexR, imxR, out csv);
                                    _latestCsv = csv;

                                    // 若连续静音超过 6 秒，或系统默认音频设备发生变化（如插拔带音频的显示器/切换声卡），立即重连默认端点
                                    if (nowTick - lastDevCheckTick > 450) {
                                        lastDevCheckTick = nowTick;
                                        try {
                                            IMMDevice curDev = null;
                                            if (enumerator.GetDefaultAudioEndpoint(0, usedRole, out curDev) == 0 && curDev != null) {
                                                string curId = "";
                                                curDev.GetId(out curId);
                                                if (!string.IsNullOrEmpty(boundId) && !string.IsNullOrEmpty(curId) && curId != boundId) {
                                                    break;
                                                }
                                            }
                                        } catch {}
                                    }
                                    if (csv == "SILENT" && (nowTick - sessionStartTick > 6000) && (nowTick - lastAudioTick > 6000)) {
                                        break;
                                    }

                                    Thread.Sleep(14);
                                }
                            } catch {
                                Thread.Sleep(500);
                            } finally {
                                if (audioClient != null) {
                                    try { audioClient.Stop(); } catch {}
                                }
                                if (pwfx != IntPtr.Zero) {
                                    try { CoTaskMemFree(pwfx); } catch {}
                                }
                            }
                        }
                    }
                }

                public static class TaskbarScanner {
                    private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

                    [DllImport("user32.dll")]
                    private static extern bool EnumChildWindows(IntPtr hWndParent, EnumWindowsProc lpEnumFunc, IntPtr lParam);

                    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
                    private static extern int GetClassNameW(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);

                    public static string GetSpectrumCsv() {
                        return AudioLoopbackAnalyzer.GetLatestSpectrumCsv();
                    }

                    private static void CollectFromRoot(AutomationElement root, List<AutomationElement> list) {
                        if (root == null) return;
                        try {
                            AutomationElementCollection col = root.FindAll(TreeScope.Descendants, Condition.TrueCondition);
                            if (col != null) {
                                for (int i = 0; i < col.Count; i++) {
                                    list.Add(col[i]);
                                }
                            }
                        } catch {}
                    }

                    public static string ScanCsv(string tbHwndStr, int monLeft, int monTop, int monWidth, int tbHeight, int fallbackTrayLeft, bool isCenteredTaskbar, int selfPid) {
                        int appsLeft = isCenteredTaskbar ? (monLeft + (int)(monWidth * 0.35)) : monLeft;
                        int appsRight = monLeft + (int)(monWidth * 0.62);
                        int widgetsRight = monLeft;
                        int trayLeft = fallbackTrayLeft;
                        int matchedCount = 0;

                        try {
                            long hwndVal = 0;
                            if (!long.TryParse(tbHwndStr, out hwndVal) || hwndVal == 0) {
                                return string.Format("{0},{1},{2},{3},0", appsLeft, appsRight, widgetsRight, trayLeft);
                            }
                            IntPtr tbHwnd = new IntPtr(hwndVal);

                            List<IntPtr> targetHwnds = new List<IntPtr>();
                            targetHwnds.Add(tbHwnd);

                            EnumChildWindows(tbHwnd, (child, lParam) => {
                                StringBuilder sb = new StringBuilder(128);
                                if (GetClassNameW(child, sb, 128) > 0) {
                                    string cName = sb.ToString();
                                    if (cName.IndexOf("DesktopWindowContentBridge", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        cName.IndexOf("MSTaskListWClass", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        cName.IndexOf("TrayNotifyWnd", StringComparison.OrdinalIgnoreCase) >= 0) {
                                        targetHwnds.Add(child);
                                    }
                                }
                                return true;
                            }, IntPtr.Zero);

                            List<AutomationElement> allEls = new List<AutomationElement>();
                            for (int hIdx = 0; hIdx < targetHwnds.Count; hIdx++) {
                                try {
                                    CollectFromRoot(AutomationElement.FromHandle(targetHwnds[hIdx]), allEls);
                                } catch {}
                            }

                            List<Rect> candidateButtons = new List<Rect>();
                            int startBtnLeft = -1;
                            int minTrayX = trayLeft;
                            int rightHalfThreshold = monLeft + (int)(monWidth * 0.52);

                            for (int i = 0; i < allEls.Count; i++) {
                                try {
                                    AutomationElement el = allEls[i];
                                    AutomationElement.AutomationElementInformation cur = el.Current;
                                    if (cur.ProcessId == selfPid) continue;
                                    if (cur.IsOffscreen) continue;

                                    Rect r = cur.BoundingRectangle;
                                    if (r.IsEmpty || r.Width < 6 || r.Height < 6) continue;
                                    if (r.Width > 380 || r.Height > 96) continue;
                                    if (r.Left < monLeft - 12 || r.Right > monLeft + monWidth + 12) continue;

                                    string cls = cur.ClassName ?? "";
                                    string aid = cur.AutomationId ?? "";
                                    string name = cur.Name ?? "";

                                    if (r.Left > rightHalfThreshold) {
                                        if (cls.IndexOf("SystemTray", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("SystemTray", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("Notify", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("Overflow", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("Chevron", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("InputIndicator", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            cls.IndexOf("TrayNotify", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            cls.IndexOf("Clock", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("Clock", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("Bell", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            aid.IndexOf("QuickSettings", StringComparison.OrdinalIgnoreCase) >= 0) {
                                            if ((int)r.Left < minTrayX) {
                                                minTrayX = (int)r.Left;
                                            }
                                            continue;
                                        }
                                    }

                                    if (r.Left < monLeft + 260) {
                                        if (aid.IndexOf("Widgets", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            cls.IndexOf("Widgets", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            name.IndexOf("小组件", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                            name.IndexOf("Widgets", StringComparison.OrdinalIgnoreCase) >= 0) {
                                            widgetsRight = Math.Max(widgetsRight, (int)r.Right);
                                            continue;
                                        }
                                    }

                                    if (aid == "StartButton" || cls == "Start" || name == "开始" || name == "Start") {
                                        if (startBtnLeft < 0 || (int)r.Left < startBtnLeft) startBtnLeft = (int)r.Left;
                                        candidateButtons.Add(r);
                                        continue;
                                    }

                                    bool isAppBtn = (
                                        cls.IndexOf("TaskList", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        cls.IndexOf("ExperienceToggleButton", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        cls.IndexOf("AppButton", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        cls.IndexOf("LaunchList", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        aid.IndexOf("Search", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                        aid == "TaskViewButton" ||
                                        aid.StartsWith("Appid:", StringComparison.OrdinalIgnoreCase) ||
                                        cur.ControlType == ControlType.Button ||
                                        cur.ControlType == ControlType.CheckBox
                                    );

                                    if (isAppBtn && r.Width >= 16 && r.Height >= 14) {
                                        candidateButtons.Add(r);
                                    }
                                } catch {}
                            }

                            trayLeft = minTrayX;

                            List<Rect> validBtns = new List<Rect>();
                            for (int i = 0; i < candidateButtons.Count; i++) {
                                Rect br = candidateButtons[i];
                                if ((int)br.Right <= trayLeft - 2) {
                                    validBtns.Add(br);
                                }
                            }

                            matchedCount = validBtns.Count;

                            if (validBtns.Count > 0) {
                                validBtns.Sort((a, b) => a.Left.CompareTo(b.Left));

                                List<Rect> clusters = new List<Rect>();
                                Rect curCluster = validBtns[0];
                                for (int i = 1; i < validBtns.Count; i++) {
                                    Rect b = validBtns[i];
                                    if (b.Left - curCluster.Right <= 48) {
                                        double minL = Math.Min(curCluster.Left, b.Left);
                                        double maxR = Math.Max(curCluster.Right, b.Right);
                                        curCluster = new Rect(minL, curCluster.Top, maxR - minL, curCluster.Height);
                                    } else {
                                        clusters.Add(curCluster);
                                        curCluster = b;
                                    }
                                }
                                clusters.Add(curCluster);

                                if (clusters.Count > 1) {
                                    Rect lastC = clusters[clusters.Count - 1];
                                    if (lastC.Left > monLeft + monWidth * 0.72 && lastC.Right >= trayLeft - 42 && lastC.Width < 180) {
                                        trayLeft = Math.Min(trayLeft, (int)lastC.Left);
                                        clusters.RemoveAt(clusters.Count - 1);
                                    }
                                }

                                if (isCenteredTaskbar && clusters.Count > 1) {
                                    Rect firstC = clusters[0];
                                    if (firstC.Left < monLeft + 80 && firstC.Right < monLeft + 260) {
                                        widgetsRight = Math.Max(widgetsRight, (int)firstC.Right);
                                        clusters.RemoveAt(0);
                                    }
                                }

                                if (clusters.Count > 0) {
                                    appsLeft = (int)clusters[0].Left;
                                    appsRight = (int)clusters[clusters.Count - 1].Right;
                                }
                            }
                        } catch {}

                        return string.Format("{0},{1},{2},{3},{4}", appsLeft, appsRight, widgetsRight, trayLeft, matchedCount);
                    }
                }
            }
            """
            provider = CSharpCodeProvider()
            cp = CompilerParameters()
            cp.GenerateInMemory = False
            cp.OutputAssembly = dll_path
            cp.ReferencedAssemblies.Add(os.path.join(rt_dir, "System.dll"))
            for dll_name in ("WindowsBase.dll", "UIAutomationClient.dll", "UIAutomationTypes.dll"):
                full_p = os.path.join(wpf_dir, dll_name)
                cp.ReferencedAssemblies.Add(full_p if os.path.exists(full_p) else dll_name)

            res = provider.CompileAssemblyFromSource(cp, code)
            if res.Errors.HasErrors:
                return None

        clr.AddReference(dll_path)
        from ThefenTaskbarScannerNs import TaskbarScanner
        _SCANNER_CLASS = TaskbarScanner
    except Exception:
        pass
    return _SCANNER_CLASS

_UIA_REFRESH_LOCK = threading.Lock()
_UIA_BG_RUNNING = False

def invalidate_taskbar_uia_cache():
    global _LAST_UIA_CACHE, _LAST_UIA_SCAN_TIME
    try:
        _UIA_CACHE.update({
            "apps_left": 0,
            "apps_right": 0,
            "left_widgets_right": 0,
            "tray_left": 0,
            "mon_left": -999999,
            "mon_top": -999999,
            "mon_w": 0,
            "tb_h": 0,
            "tb_hwnd": 0,
            "ts": 0.0,
        })
    except Exception:
        pass
    _LAST_UIA_CACHE = {}
    _LAST_UIA_SCAN_TIME = 0.0

def schedule_uia_refresh_async(cache_key, tb_hwnd: int, mon_left: int, tb_y: int, m_w: int, tb_h: int, tray_left: int, is_centered: bool):
    """在独立后台线程刷新 UIA 任务栏边界，避免阻塞 JS 桥或 WinForms UI 消息循环。"""
    global _UIA_BG_RUNNING
    with _UIA_REFRESH_LOCK:
        if _UIA_BG_RUNNING:
            return
        _UIA_BG_RUNNING = True

    def _worker():
        global _LAST_UIA_SCAN_TIME, _UIA_BG_RUNNING
        try:
            try:
                ole32.CoInitializeEx(None, 0)
            except Exception:
                pass
            res_bounds = detect_taskbar_app_bounds_uia(
                tb_hwnd, mon_left, tb_y, m_w, tb_h, tray_left, is_centered
            )
            _LAST_UIA_CACHE[cache_key] = res_bounds
            _LAST_UIA_SCAN_TIME = time.time()
        except Exception:
            pass
        finally:
            with _UIA_REFRESH_LOCK:
                _UIA_BG_RUNNING = False

    threading.Thread(target=_worker, daemon=True).start()

def detect_taskbar_app_bounds_uia(tb_hwnd: int, mon_left: int, mon_top: int, mon_w: int, tb_h: int, tray_left: int, is_centered: bool) -> tuple:
    now = time.time()
    if (
        (now - _UIA_CACHE["ts"] < 0.10)
        and (_UIA_CACHE["apps_right"] != 0)
        and (_UIA_CACHE.get("tb_hwnd") == tb_hwnd)
        and (_UIA_CACHE["mon_left"] == mon_left)
        and (_UIA_CACHE.get("mon_top") == mon_top)
        and (_UIA_CACHE.get("mon_w") == mon_w)
        and (_UIA_CACHE.get("tb_h") == tb_h)
    ):
        return (
            _UIA_CACHE["apps_left"],
            _UIA_CACHE["apps_right"],
            _UIA_CACHE["left_widgets_right"],
            _UIA_CACHE["tray_left"] or tray_left,
        )

    scanner = get_taskbar_scanner_class()
    if scanner is not None:
        try:
            csv_str = scanner.ScanCsv(
                str(int(tb_hwnd)),
                int(mon_left),
                int(mon_top),
                int(mon_w),
                int(tb_h),
                int(tray_left),
                bool(is_centered),
                int(_MY_PID)
            )
            if csv_str:
                parts = [int(x) for x in str(csv_str).split(",")]
                if len(parts) >= 4:
                    a_left, a_right, w_right, t_left = parts[0], parts[1], parts[2], parts[3]
                    _UIA_CACHE.update({
                        "apps_left": a_left,
                        "apps_right": a_right,
                        "left_widgets_right": w_right,
                        "tray_left": t_left,
                        "mon_left": mon_left,
                        "mon_top": mon_top,
                        "mon_w": mon_w,
                        "tb_h": tb_h,
                        "tb_hwnd": tb_hwnd,
                        "ts": now
                    })
                    return a_left, a_right, w_right, t_left
        except Exception:
            pass

    default_left = (mon_left + int(mon_w * 0.35)) if is_centered else mon_left
    return default_left, mon_left + int(mon_w * 0.65), mon_left, tray_left

def find_taskbar_hwnd_for_monitor(chosen_mon: dict) -> int:
    if chosen_mon.get("is_primary", True):
        h = user32.FindWindowW("Shell_TrayWnd", None)
        if h:
            return h
    cur = None
    while True:
        cur = user32.FindWindowExW(None, cur, "Shell_SecondaryTrayWnd", None)
        if not cur:
            break
        r = RECT()
        if user32.GetWindowRect(cur, ctypes.byref(r)):
            cx = (r.left + r.right) // 2
            cy = (r.top + r.bottom) // 2
            if chosen_mon["left"] <= cx <= chosen_mon["right"] and chosen_mon["top"] <= cy <= chosen_mon["bottom"]:
                return cur
    return user32.FindWindowW("Shell_TrayWnd", None) or 0

def get_target_taskbar_metrics(monitor_id: str = "PRIMARY", use_uia: bool = True) -> dict:
    raw_monitors = []

    def _cb(hMonitor, hdcMonitor, lprcMonitor, dwData):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hMonitor, ctypes.byref(mi)):
            raw_monitors.append({
                "hmonitor": int(hMonitor or 0),
                "is_primary": bool(mi.dwFlags & 1),
                "left": mi.rcMonitor.left,
                "top": mi.rcMonitor.top,
                "right": mi.rcMonitor.right,
                "bottom": mi.rcMonitor.bottom,
                "work_top": mi.rcWork.top,
                "work_bottom": mi.rcWork.bottom,
            })
        return 1

    try:
        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
    except Exception:
        pass

    raw_monitors.sort(key=lambda m: (0 if m["is_primary"] else 1, m["left"], m["top"]))
    chosen_mon = raw_monitors[0] if raw_monitors else {"hmonitor": 0, "is_primary": True, "left": 0, "top": 0, "right": 1920, "bottom": 1080, "work_top": 0, "work_bottom": 1032}

    if monitor_id and monitor_id != "PRIMARY":
        for idx, m in enumerate(raw_monitors):
            if f"DISPLAY_{idx + 1}" == monitor_id:
                chosen_mon = m
                break

    m_w = max(100, chosen_mon["right"] - chosen_mon["left"])
    tb_h = max(24, chosen_mon["bottom"] - chosen_mon["work_bottom"])
    tb_y = chosen_mon["bottom"] - tb_h
    if abs(chosen_mon["work_top"] - chosen_mon["top"]) > tb_h:
        tb_h = max(24, chosen_mon["work_top"] - chosen_mon["top"])
        tb_y = chosen_mon["top"]

    is_centered = is_system_taskbar_centered()
    tb_hwnd = find_taskbar_hwnd_for_monitor(chosen_mon)
    mon_dpi_scale = get_monitor_dpi_scale(chosen_mon.get("hmonitor", 0), tb_hwnd)

    # 副屏 Windows 11 任务栏通常没有 TrayNotifyWnd（有时仅有时钟或无托盘区），按目标屏 DPI 缩放兜底边距，避免硬编码 180px 误砍空间
    default_tray_pad = int(round((160 if chosen_mon.get("is_primary", True) else 16) * mon_dpi_scale))
    tray_left = chosen_mon["right"] - default_tray_pad
    apps_left = (chosen_mon["left"] + int(m_w * 0.35)) if is_centered else chosen_mon["left"]
    apps_right = chosen_mon["left"] + int(m_w * 0.65)
    left_widgets_right = chosen_mon["left"]

    if tb_hwnd:
        r = RECT()
        if user32.GetWindowRect(tb_hwnd, ctypes.byref(r)):
            tb_y = r.top
            tb_h = max(18, r.bottom - r.top)
        tray_hwnd = user32.FindWindowExW(tb_hwnd, None, "TrayNotifyWnd", None)
        if tray_hwnd:
            tr = RECT()
            if user32.GetWindowRect(tray_hwnd, ctypes.byref(tr)) and tr.left > chosen_mon["left"]:
                tray_left = tr.left
        global _LAST_UIA_CACHE, _LAST_UIA_SCAN_TIME
        if use_uia:
            now_t = time.time()
            cache_key = (tb_hwnd, chosen_mon["left"], chosen_mon["top"], m_w, tb_h, round(mon_dpi_scale, 3), is_centered)
            cached_bounds = _LAST_UIA_CACHE.get(cache_key)
            if cached_bounds is not None:
                apps_left, apps_right, left_widgets_right, tray_left = cached_bounds
                if now_t - _LAST_UIA_SCAN_TIME >= 2.5:
                    schedule_uia_refresh_async(cache_key, tb_hwnd, chosen_mon["left"], tb_y, m_w, tb_h, tray_left, is_centered)
            else:
                schedule_uia_refresh_async(cache_key, tb_hwnd, chosen_mon["left"], tb_y, m_w, tb_h, tray_left, is_centered)

    return {
        "x": chosen_mon["left"],
        "y": tb_y,
        "w": m_w,
        "h": tb_h,
        "mon_left": chosen_mon["left"],
        "mon_top": chosen_mon["top"],
        "mon_right": chosen_mon["right"],
        "mon_bottom": chosen_mon["bottom"],
        "dpi_scale": mon_dpi_scale,
        "tb_hwnd": tb_hwnd or 0,
        "is_centered": is_centered,
        "apps_left": apps_left,
        "apps_right": apps_right,
        "left_widgets_right": left_widgets_right,
        "tray_left": tray_left
    }

def apply_hwnd_layered_transparency(hwnd: int):
    if not hwnd:
        return
    try:
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        clean_style = (style & ~(WS_CAPTION | WS_THICKFRAME | WS_BORDER | WS_DLGFRAME | WS_SYSMENU)) | WS_POPUP | WS_VISIBLE
        if clean_style != style:
            user32.SetWindowLongW(hwnd, GWL_STYLE, clean_style)

        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        target_ex = ex_style | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOPMOST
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

def ensure_taskbar_topmost(hwnd: int, tb_hwnd: int = 0):
    """确保任务栏歌词始终处于 Shell_TrayWnd 之上的最顶层，防止开始菜单/失焦/任务栏点击后被遮挡"""
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        if not tb_hwnd or not user32.IsWindow(tb_hwnd):
            tb_hwnd = get_primary_taskbar_hwnd()
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        need_reassert = ((ex_style & WS_EX_TOPMOST) == 0) or (not user32.IsWindowVisible(hwnd))
        if not need_reassert and tb_hwnd:
            cur = user32.GetWindow(hwnd, GW_HWNDPREV)
            steps = 0
            seen = set()
            while cur and steps < 400:
                cur_int = int(cur)
                if cur_int in seen:
                    break
                seen.add(cur_int)
                if cur_int == int(tb_hwnd):
                    need_reassert = True
                    break
                cur = user32.GetWindow(cur, GW_HWNDPREV)
                steps += 1
        flags_top = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS
        if need_reassert:
            user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS)
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags_top)
        else:
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags_top)
    except Exception:
        pass

def fire_js_async(win_obj, api_obj, script: str, drop_flag_attr: str = ""):
    """非阻塞触发 WebView2 JS 执行（BeginInvoke + ExecuteScriptAsync），彻底杜绝 evaluate_js 的 Invoke+Semaphore 死锁。"""
    if not win_obj or not script:
        return
    if api_obj is not None and not getattr(api_obj, "_page_loaded", False):
        return
    if drop_flag_attr and api_obj is not None and getattr(api_obj, drop_flag_attr, False):
        return
    try:
        import clr
        clr.AddReference("System.Windows.Forms")
        import System.Windows.Forms
        native_form = getattr(win_obj, "native", None)
        if native_form and not getattr(native_form, "IsDisposed", False):
            if drop_flag_attr and api_obj is not None:
                setattr(api_obj, drop_flag_attr, True)

            def _exec_ui():
                try:
                    for ctrl in native_form.Controls:
                        if getattr(ctrl, "IsDisposed", False):
                            continue
                        if hasattr(ctrl, "ExecuteScriptAsync") and getattr(ctrl, "CoreWebView2", None) is not None:
                            ctrl.ExecuteScriptAsync(script)
                            break
                except Exception:
                    pass
                finally:
                    if drop_flag_attr and api_obj is not None:
                        try:
                            setattr(api_obj, drop_flag_attr, False)
                        except Exception:
                            pass

            if getattr(native_form, "InvokeRequired", False):
                native_form.BeginInvoke(System.Windows.Forms.MethodInvoker(_exec_ui))
            else:
                _exec_ui()
    except Exception:
        if drop_flag_attr and api_obj is not None:
            try:
                setattr(api_obj, drop_flag_attr, False)
            except Exception:
                pass

def sync_webview_controller_bounds(win_obj):
    """在跨屏移动、DPI 变更或显示器拓扑变化后，强制同步 WinForms 容器与 CoreWebView2Controller 边界。"""
    if not win_obj:
        return
    try:
        import clr
        clr.AddReference("System.Windows.Forms")
        import System.Windows.Forms
        native_form = getattr(win_obj, "native", None)
        if not native_form:
            return

        def _sync_ui():
            try:
                for ctrl in native_form.Controls:
                    try:
                        if ctrl.Size != native_form.ClientSize:
                            ctrl.Size = native_form.ClientSize
                    except Exception:
                        pass
                    controller = getattr(ctrl, "CoreWebView2Controller", None)
                    if controller is not None:
                        try:
                            controller.Bounds = ctrl.ClientRectangle
                        except Exception:
                            pass
                        try:
                            controller.NotifyParentWindowPositionChanged()
                        except Exception:
                            pass
            except Exception:
                pass

        if getattr(native_form, "InvokeRequired", False):
            native_form.BeginInvoke(System.Windows.Forms.MethodInvoker(_sync_ui))
        else:
            _sync_ui()
    except Exception:
        pass

def apply_taskbar_clean_transparency(api_obj, win_obj, hide_from_taskbar_once: bool = False):
    if api_obj and api_obj._hwnd and user32.IsWindow(api_obj._hwnd):
        apply_hwnd_layered_transparency(api_obj._hwnd)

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

                # 挂载我们自己的系统事件监听器，确保无论是主题变更、任务管理器重启还是显示器/分辨率变化，都即时恢复透明并重排布局
                if not getattr(native_form, "_thefen_sys_hooked", False):
                    native_form._thefen_sys_hooked = True
                    def _sys_event_cb(sender, e):
                        def _on_pref_worker():
                            try:
                                apply_taskbar_clean_transparency(api_obj, win_obj, False)
                                if api_obj is not None and getattr(api_obj, "_page_loaded", False):
                                    api_obj.reposition_window(notify_js=True)
                            except Exception:
                                pass
                        threading.Thread(target=_on_pref_worker, daemon=True).start()

                    def _display_event_cb(sender, e):
                        def _on_display_worker():
                            try:
                                invalidate_taskbar_uia_cache()
                                if api_obj is not None:
                                    api_obj._last_geometry_tuple = None
                                    api_obj._last_display_key = None
                                    api_obj._last_pos_tuple = None
                                apply_taskbar_clean_transparency(api_obj, win_obj, False)
                                sync_webview_controller_bounds(win_obj)
                                if api_obj is not None:
                                    api_obj.reposition_window(notify_js=True)
                                fire_js_async(win_obj, api_obj, "window.__onTaskbarDisplayChanged && window.__onTaskbarDisplayChanged()")
                            except Exception:
                                pass
                        threading.Thread(target=_on_display_worker, daemon=True).start()

                    try:
                        import Microsoft.Win32
                        Microsoft.Win32.SystemEvents.UserPreferenceChanged += _sys_event_cb
                        Microsoft.Win32.SystemEvents.DisplaySettingsChanged += _display_event_cb
                    except Exception:
                        pass

                def _ui_work():
                    try:
                        none_border = getattr(System.Windows.Forms.FormBorderStyle, "None")
                        if native_form.FormBorderStyle != none_border:
                            native_form.FormBorderStyle = none_border
                        if hide_from_taskbar_once and native_form.ShowInTaskbar:
                            native_form.ShowInTaskbar = False
                        if not native_form.TopMost:
                            native_form.TopMost = True
                        if not native_form.Visible:
                            native_form.Visible = True
                        black_col = System.Drawing.Color.FromArgb(255, 0, 0, 0)
                        trans_col = System.Drawing.Color.FromArgb(0, 0, 0, 0)
                        if native_form.BackColor != black_col:
                            native_form.BackColor = black_col
                        if native_form.TransparencyKey != black_col:
                            native_form.TransparencyKey = black_col
                        for ctrl in native_form.Controls:
                            ctrl.BackColor = black_col
                            if hasattr(ctrl, "DefaultBackgroundColor"):
                                ctrl.DefaultBackgroundColor = trans_col
                            controller = getattr(ctrl, "CoreWebView2Controller", None)
                            if controller is not None:
                                if hasattr(controller, "DefaultBackgroundColor"):
                                    controller.DefaultBackgroundColor = trans_col
                                try:
                                    if controller.Bounds != ctrl.ClientRectangle:
                                        controller.Bounds = ctrl.ClientRectangle
                                except Exception:
                                    pass
                        h = extract_hwnd_safe(native_form)
                        if h:
                            if api_obj is not None:
                                api_obj._hwnd = h
                            apply_hwnd_layered_transparency(h)
                            tb_h = getattr(api_obj, "_last_tb_hwnd", 0) if api_obj is not None else 0
                            ensure_taskbar_topmost(h, tb_h)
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

class TaskbarLyricAPI:
    def __init__(self):
        self._hwnd = None
        self._win_ref = None
        self._monitor_id = "PRIMARY"
        self._pos = "right"
        self._width_mode = "dynamic"
        self._left_margin = 16
        self._right_margin = 16
        self._max_width = 440
        self._content_width = 240
        self._sim_center_w = 0
        self._is_squeezed_hidden = False
        self._last_geometry_tuple = None
        self._last_cfg_mtime = 0.0
        self._btn_rects = {}
        self._controls_enabled = False
        self._current_monitor_rect = None
        self._last_display_key = None
        self._last_pos_tuple = None
        self._last_res_dict = None
        self._reposition_lock = threading.Lock()
        self._js_spec_pending = False
        self._current_dpi_scale = 1.0
        self._last_tb_hwnd = 0
        self._page_loaded = False
        self.sync_from_disk_config()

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
                self._monitor_id = str(s.get("tbMonitorId", "PRIMARY"))
                self._pos = str(s.get("tbPos", "right"))
                self._width_mode = str(s.get("tbWidthMode", "dynamic"))
                self._left_margin = int(s.get("tbLeftMargin", 16))
                self._right_margin = int(s.get("tbRightMargin", 16))
                self._max_width = max(120, int(s.get("tbMaxWidth", 440)))
                self._sim_center_w = int(s.get("debugSimCenterWidth", 0)) if s.get("debugSimCenterEnabled") else 0
        except Exception:
            pass

    def _bind_window(self, win):
        self._win_ref = win

    def _get_hwnd(self):
        if self._hwnd and user32.IsWindow(self._hwnd):
            return self._hwnd
        if self._win_ref:
            nf = getattr(self._win_ref, "native", None)
            if nf:
                h = extract_hwnd_safe(nf)
                if h and user32.IsWindow(h):
                    self._hwnd = h
                    return h
        self._hwnd = user32.FindWindowW(None, "Thefen Taskbar Lyric Host")
        return self._hwnd

    def sync_hit_zones(self, payload_json: str):
        try:
            data = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
            if isinstance(data, dict):
                self._controls_enabled = bool(data.get("enabled", False))
                if isinstance(data.get("buttons"), dict):
                    self._btn_rects = data["buttons"]
        except Exception:
            pass
        return True

    def hit_test_css_point(self, css_x: float, css_y: float) -> str:
        if not self._controls_enabled or self._is_squeezed_hidden or not self._btn_rects:
            return ""
        pad = 3.0
        for bid, br in self._btn_rects.items():
            if (br["l"] - pad <= css_x <= br["r"] + pad) and (br["t"] - pad <= css_y <= br["b"] + pad):
                return bid
        return ""

    def handle_ll_mouse_down(self, pt_x: int, pt_y: int) -> bool:
        if not self._controls_enabled or self._is_squeezed_hidden:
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
        css_x = (pt_x - r.left) / dpi_scale
        css_y = (pt_y - r.top) / dpi_scale

        hit = self.hit_test_css_point(css_x, css_y)
        if not hit:
            return False

        fire_js_async(self._win_ref, self, f"window.triggerNativeButtonClick && window.triggerNativeButtonClick('{hit}')")
        return True

    def update_layout(self, monitor_id="PRIMARY", pos="right", width_mode="dynamic", left_margin=16, right_margin=16, max_w=440, content_w=0, sim_center_w=0) -> dict:
        self._monitor_id = str(monitor_id or "PRIMARY")
        self._pos = str(pos or "right")
        self._width_mode = str(width_mode or "dynamic")
        self._left_margin = int(left_margin)
        self._right_margin = int(right_margin)
        self._max_width = max(120, int(max_w))
        if content_w and int(content_w) > 0:
            self._content_width = max(60, int(content_w))
        self._sim_center_w = int(sim_center_w or 0)
        return self.reposition_window(notify_js=False)

    def reposition_window(self, notify_js: bool = True) -> dict:
        h = self._get_hwnd()
        if not h:
            return {"allocatedWidth": 0, "status": "初始化中", "pos": self._pos}

        if not self._reposition_lock.acquire(timeout=0.04):
            return self._last_res_dict or {"allocatedWidth": 0, "status": "初始化中", "pos": self._pos}

        try:
            self.sync_from_disk_config()
            m = get_target_taskbar_metrics(self._monitor_id, use_uia=True)
            self._last_tb_hwnd = m.get("tb_hwnd", 0) or 0
            mon_rect = (m.get("mon_left", 0), m.get("mon_top", 0), m.get("mon_right", 1920), m.get("mon_bottom", 1080))
            self._current_monitor_rect = mon_rect
            is_tb_light = is_windows_taskbar_light()

            # 必须优先使用目标显示器的 DPI，而不是窗口移动前旧显示器的 DPI
            dpi_scale = float(m.get("dpi_scale") or 0) or get_window_dpi_scale(h)
            self._current_dpi_scale = dpi_scale
            display_key = (mon_rect, round(dpi_scale, 3), int(self._last_tb_hwnd))
            display_changed = (display_key != getattr(self, "_last_display_key", None))
            target_h = max(18, m["h"])

            ex_now = user32.GetWindowLongW(h, GWL_EXSTYLE)
            req_ex = WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOPMOST
            if display_changed or ((ex_now & req_ex) != req_ex):
                apply_hwnd_layered_transparency(h)

            phys_content_w = int(round(self._content_width * dpi_scale))
            phys_max_w = int(round(self._max_width * dpi_scale))
            phys_left_margin = int(round(self._left_margin * dpi_scale))
            phys_right_margin = int(round(self._right_margin * dpi_scale))

            center_x = m["x"] + m["w"] // 2
            if self._sim_center_w > 0:
                sim_phys_w = int(round(self._sim_center_w * dpi_scale))
                apps_left = center_x - sim_phys_w // 2
                apps_right = center_x + sim_phys_w // 2
                is_centered_tb = True
            else:
                apps_left = m["apps_left"]
                apps_right = m["apps_right"]
                is_centered_tb = bool(m.get("is_centered", True)) and ((apps_left - m["x"]) > int(60 * dpi_scale))

            min_hide_phys_w = int(76 * dpi_scale)

            if self._pos == "left":
                auto_left_start = max(m["x"], m.get("left_widgets_right", m["x"]))
                l_zone_left = auto_left_start + phys_left_margin
                l_zone_right = apps_left - int(28 * dpi_scale)
                if is_centered_tb and (l_zone_right - l_zone_left) >= min_hide_phys_w:
                    zone_left = l_zone_left
                    zone_right = l_zone_right
                else:
                    zone_left = apps_right + int(24 * dpi_scale)
                    zone_right = m["tray_left"] - phys_right_margin
            else:
                zone_left = apps_right + int(24 * dpi_scale)
                zone_right = m["tray_left"] - phys_right_margin

            avail_space = zone_right - zone_left

            if avail_space < min_hide_phys_w:
                self._is_squeezed_hidden = True
                self._last_display_key = display_key
                res_dict = {
                    "currentLineWidth": self._content_width,
                    "allocatedWidth": max(0, int(round(avail_space / dpi_scale))),
                    "status": "空间过小已自动隐藏",
                    "squeezedHidden": True,
                    "isTaskbarLight": is_tb_light,
                    "pos": self._pos,
                    "appsLeft": apps_left,
                    "appsRight": apps_right,
                    "trayLeft": m["tray_left"],
                    "dpiScale": round(dpi_scale, 3),
                    "monitorRect": list(mon_rect),
                }
                self._last_res_dict = res_dict
                cur_geom = (-1, 0, int(apps_left), int(apps_right), int(m["tray_left"]), True, is_tb_light, display_key)
                if cur_geom != self._last_geometry_tuple:
                    self._last_geometry_tuple = cur_geom
                    if notify_js and self._win_ref and self._page_loaded:
                        fire_js_async(self._win_ref, self, f"window.onBackendTaskbarMetricsChanged && window.onBackendTaskbarMetricsChanged({json.dumps(res_dict)})")
                return res_dict

            self._is_squeezed_hidden = False

            if self._width_mode == "fill":
                target_w = avail_space
            elif self._width_mode == "dynamic":
                target_w = max(min_hide_phys_w, min(phys_content_w, min(phys_max_w, avail_space)))
            else:
                target_w = max(min_hide_phys_w, min(phys_max_w, avail_space))

            if self._pos == "right":
                target_x = zone_right - target_w
                if target_x < apps_right + int(20 * dpi_scale):
                    target_x = apps_right + int(20 * dpi_scale)
                    target_w = max(0, zone_right - target_x)
            else:
                target_x = zone_left
                if is_centered_tb:
                    max_safe_w = max(0, apps_left - int(24 * dpi_scale) - target_x)
                    target_w = min(target_w, max_safe_w)

            target_y = m["y"]

            pos_tuple = (int(target_x), int(target_y), int(target_w), int(target_h))
            if pos_tuple != self._last_pos_tuple or not user32.IsWindowVisible(h):
                self._last_pos_tuple = pos_tuple
                user32.SetWindowPos(
                    h, HWND_TOPMOST,
                    pos_tuple[0], pos_tuple[1], pos_tuple[2], pos_tuple[3],
                    SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS
                )
            ensure_taskbar_topmost(h, self._last_tb_hwnd)

            # 跨屏或 DPI 变更后同步 CoreWebView2Controller 边界，防止内部视口滞留在旧缩放倍率
            if display_changed:
                self._last_display_key = display_key
                sync_webview_controller_bounds(self._win_ref)

            alloc_css_w = int(round(target_w / dpi_scale))
            is_scrolling = alloc_css_w < (self._content_width - 2)

            res_dict = {
                "currentLineWidth": self._content_width,
                "allocatedWidth": alloc_css_w,
                "status": "滚动显示" if is_scrolling else "全显示",
                "squeezedHidden": False,
                "isTaskbarLight": is_tb_light,
                "pos": self._pos,
                "appsLeft": apps_left,
                "appsRight": apps_right,
                "trayLeft": m["tray_left"],
                "dpiScale": round(dpi_scale, 3),
                "monitorRect": list(mon_rect),
            }
            self._last_res_dict = res_dict

            cur_geom = (int(target_x), int(target_w), int(apps_left), int(apps_right), int(m["tray_left"]), False, is_tb_light, display_key)
            if cur_geom != self._last_geometry_tuple:
                self._last_geometry_tuple = cur_geom
                if notify_js and self._win_ref and self._page_loaded:
                    fire_js_async(self._win_ref, self, f"window.onBackendTaskbarMetricsChanged && window.onBackendTaskbarMetricsChanged({json.dumps(res_dict)})")

            return res_dict
        finally:
            self._reposition_lock.release()

    def close_process(self):
        cleanup_taskbar_process()
        h = self._get_hwnd()
        if h:
            try: user32.ShowWindow(h, 0)
            except Exception: pass
        os._exit(0)

def cleanup_taskbar_process():
    """彻底卸载低级鼠标钩子，避免关闭任务栏歌词时引发系统鼠标卡顿"""
    global _GLOBAL_TB_MOUSE_HOOK_HANDLE
    try:
        if _GLOBAL_TB_MOUSE_HOOK_HANDLE:
            user32.UnhookWindowsHookEx(_GLOBAL_TB_MOUSE_HOOK_HANDLE)
            _GLOBAL_TB_MOUSE_HOOK_HANDLE = None
    except Exception:
        pass

_GLOBAL_TB_MOUSE_HOOK_PROC = None
_GLOBAL_TB_MOUSE_HOOK_HANDLE = None
_TB_SWALLOWED_LBUTTONDOWN = False

def start_low_level_mouse_hook_thread(api: TaskbarLyricAPI):
    def _hook_thread():
        global _GLOBAL_TB_MOUSE_HOOK_PROC, _GLOBAL_TB_MOUSE_HOOK_HANDLE, _TB_SWALLOWED_LBUTTONDOWN

        def _ll_mouse_cb(nCode, wParam, lParam):
            global _TB_SWALLOWED_LBUTTONDOWN
            try:
                if nCode >= 0:
                    if wParam == WM_LBUTTONDOWN and lParam:
                        ms = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                        if api.handle_ll_mouse_down(ms.pt.x, ms.pt.y):
                            _TB_SWALLOWED_LBUTTONDOWN = True
                            return 1
                    elif wParam == WM_LBUTTONUP:
                        if _TB_SWALLOWED_LBUTTONDOWN:
                            _TB_SWALLOWED_LBUTTONDOWN = False
                            return 1
            except Exception:
                pass
            return user32.CallNextHookEx(_GLOBAL_TB_MOUSE_HOOK_HANDLE, nCode, wParam, lParam)

        _GLOBAL_TB_MOUSE_HOOK_PROC = HOOKPROC(_ll_mouse_cb)
        _GLOBAL_TB_MOUSE_HOOK_HANDLE = user32.SetWindowsHookExW(WH_MOUSE_LL, _GLOBAL_TB_MOUSE_HOOK_PROC, None, 0)

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=_hook_thread, daemon=True).start()

def taskbar_topmost_watchdog_thread(api: TaskbarLyricAPI):
    """独立轻量置顶守护线程：不调用 UIA 或 evaluate_js，避免任何卡顿/卡死导致任务栏歌词掉置顶"""
    while True:
        try:
            if api._page_loaded and not api._is_squeezed_hidden:
                h = api._get_hwnd()
                if h and user32.IsWindow(h):
                    ensure_taskbar_topmost(h, api._last_tb_hwnd or 0)
        except Exception:
            pass
        time.sleep(0.15)

def taskbar_topmost_guardian_loop(api: TaskbarLyricAPI):
    try:
        ole32.CoInitializeEx(None, 2)
    except Exception:
        pass

    time.sleep(0.05)
    for idx in range(8):
        apply_taskbar_clean_transparency(api, api._win_ref, hide_from_taskbar_once=(idx == 0))
        api.reposition_window(notify_js=True)
        time.sleep(0.08)

    tick = 0
    last_hover_target = ""
    last_sent_spec_csv = ""
    last_reposition_ts = 0.0
    scanner_cls = get_taskbar_scanner_class()

    while True:
        try:
            if not api._page_loaded:
                time.sleep(0.05)
                continue
            now_ts = time.time()
            api.sync_from_disk_config()
            h = api._get_hwnd()
            if h:
                # 全屏隐藏功能已彻底移除，任务栏歌词恒定保持显示

                # 1. 推送系统实时 WASAPI + FFT 频谱数据给前端 (非阻塞异步执行 + 背压丢帧，避免阻塞 UI 线程)
                if scanner_cls is not None and api._win_ref and not api._is_squeezed_hidden:
                    try:
                        spec_csv = str(scanner_cls.GetSpectrumCsv())
                        if spec_csv != "SILENT":
                            last_sent_spec_csv = spec_csv
                            fire_js_async(api._win_ref, api, f"window.onNativeSpectrum && window.onNativeSpectrum('{spec_csv}')", drop_flag_attr="_js_spec_pending")
                        elif last_sent_spec_csv != "SILENT":
                            last_sent_spec_csv = "SILENT"
                            fire_js_async(api._win_ref, api, "window.onNativeSpectrum && window.onNativeSpectrum('SILENT')")
                    except Exception:
                        pass

                # 2. 控件原生悬停检测 (仅在有变化时非阻塞异步通知 JS)
                if api._controls_enabled and not api._is_squeezed_hidden:
                    pt = POINT2()
                    wr = RECT()
                    hover_target = ""
                    if user32.GetCursorPos(ctypes.byref(pt)) and user32.GetWindowRect(h, ctypes.byref(wr)):
                        if (wr.left <= pt.x <= wr.right) and (wr.top <= pt.y <= wr.bottom):
                            dpi_s = api._current_dpi_scale or get_window_dpi_scale(h)
                            css_x = (pt.x - wr.left) / dpi_s
                            css_y = (pt.y - wr.top) / dpi_s
                            hover_target = api.hit_test_css_point(css_x, css_y)
                    if hover_target != last_hover_target:
                        last_hover_target = hover_target
                        if api._win_ref:
                            fire_js_async(api._win_ref, api, f"window.setNativeHoverTarget && window.setNativeHoverTarget('{hover_target}')")
                elif last_hover_target != "":
                    last_hover_target = ""
                    if api._win_ref:
                        fire_js_async(api._win_ref, api, "window.setNativeHoverTarget && window.setNativeHoverTarget('')")

                # 3. 任务栏几何探测与置顶守护 (首次尚未完成 UIA 时加密至 0.2s，稳定后 0.8s)
                reposition_interval = 0.2 if not _LAST_UIA_CACHE else 0.8
                if now_ts - last_reposition_ts >= reposition_interval:
                    last_reposition_ts = now_ts
                    api.reposition_window(notify_js=True)
                elif not api._is_squeezed_hidden:
                    ensure_taskbar_topmost(h, api._last_tb_hwnd or get_primary_taskbar_hwnd())

                # 仅在窗口样式发生漂移时恢复分层透明与 WinForms 属性，避免无效循环 BeginInvoke
                if tick % 40 == 0 and api._win_ref and not api._is_squeezed_hidden:
                    ex_now = user32.GetWindowLongW(h, GWL_EXSTYLE)
                    req_ex = WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOPMOST
                    if (ex_now & req_ex) != req_ex:
                        apply_taskbar_clean_transparency(api, api._win_ref, False)
            tick += 1
        except Exception:
            pass
        time.sleep(0.045)

if __name__ == "__main__":
    start_parent_watchdog()
    html_path = get_resource_path("taskbar.html")
    api = TaskbarLyricAPI()

    m = get_target_taskbar_metrics(api._monitor_id, use_uia=False)
    api._last_tb_hwnd = m.get("tb_hwnd", 0) or 0
    init_x = m["x"] + api._left_margin if api._pos == "left" else max(m["x"], m["tray_left"] - api._right_margin - 320)
    init_w = 320
    taskbar_win = webview.create_window(
        title="Thefen Taskbar Lyric Host",
        url=html_path,
        js_api=api,
        x=int(init_x),
        y=int(m["y"]),
        width=int(init_w),
        height=max(18, int(m["h"])),
        min_size=(60, 14),
        resizable=False,
        frameless=True,
        transparent=True,
        on_top=True,
        background_color="#000000"
    )
    api._bind_window(taskbar_win)
    def _on_tb_loaded():
        api._page_loaded = True
        apply_taskbar_clean_transparency(api, taskbar_win, True)
        api.reposition_window(notify_js=True)
    taskbar_win.events.loaded += _on_tb_loaded
    taskbar_win.events.closing += lambda: api.close_process()
    start_low_level_mouse_hook_thread(api)
    threading.Thread(target=taskbar_topmost_watchdog_thread, args=(api,), daemon=True).start()
    threading.Thread(target=taskbar_topmost_guardian_loop, args=(api,), daemon=True).start()
    webview.start(debug=False)