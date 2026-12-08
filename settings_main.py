try:
    import clr
    clr.AddReference('System')
    clr.AddReference('System.Windows.Forms')
    clr.AddReference('System.Drawing')
    from System import Action
    from System.Windows.Forms import FormWindowState, DockStyle
    from System.Drawing import Size, Point
except Exception:
    pass
import pathlib
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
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
shell32 = ctypes.windll.shell32
shcore = getattr(ctypes.windll, "shcore", None)
ERROR_ALREADY_EXISTS = 183
try:
    user32.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, ctypes.c_void_p]
    user32.SetPropW.restype = wintypes.BOOL
    user32.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.GetPropW.restype = ctypes.c_void_p
except Exception:
    pass

_SHOW_EVENT = kernel32.CreateEventW(None, False, False, "Global\\AuraPrism_Settings_ShowNow_Event")
_SET_MUTEX = kernel32.CreateMutexW(None, False, "Global\\ThefenMediaPlayer_Settings_Mutex_v10")

if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
    # 若为预热参数启动且旧实例正在退出，稍等互斥锁释放后再判断，避免新主程序刚重启时预热直接自杀
    if "--start-hidden" in sys.argv:
        for _ in range(30):
            if _SET_MUTEX:
                try:
                    kernel32.CloseHandle(_SET_MUTEX)
                except Exception:
                    pass
            time.sleep(0.1)
            _SET_MUTEX = kernel32.CreateMutexW(None, False, "Global\\ThefenMediaPlayer_Settings_Mutex_v10")
            if kernel32.GetLastError() != ERROR_ALREADY_EXISTS:
                break
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        if "--start-hidden" not in sys.argv:
            if _SHOW_EVENT:
                try:
                    kernel32.SetEvent(_SHOW_EVENT)
                except Exception:
                    pass
            for _ in range(50):
                hwnd = user32.FindWindowW(None, "Aura Prism 设置")
                if hwnd and user32.GetPropW(wintypes.HWND(hwnd), "AuraPrismSettingsReady"):
                    try:
                        user32.PostMessageW(hwnd, 0x8412, 0, 0)
                    except Exception:
                        pass
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.ShowWindow(hwnd, 5)  # SW_SHOW
                    user32.SetForegroundWindow(hwnd)
                    if _SHOW_EVENT:
                        try:
                            kernel32.SetEvent(_SHOW_EVENT)
                        except Exception:
                            pass
                    break
                time.sleep(0.1)
        os._exit(0)

def _settings_global_excepthook(exc_type, exc_value, exc_traceback):
    try:
        import traceback
        err_msg = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))

        with open(LOG_FILE, "a", encoding="utf-8") as lf:
            lf.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [Settings Crash] {err_msg}\n")
    except Exception:
        pass

sys.excepthook = _settings_global_excepthook

def get_exe_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)

    return os.path.dirname(os.path.abspath(__file__))

EXE_BASE_DIR = get_exe_dir()
LOG_FILE = os.path.join(EXE_BASE_DIR, "thefen_media_player_log.log")
PRESETS_DIR = os.path.join(EXE_BASE_DIR, "thefen_presets")
DEFAULT_PRESETS_DIR = os.path.join(EXE_BASE_DIR, "thefen_default_presets")

os.makedirs(PRESETS_DIR, exist_ok=True)

os.makedirs(DEFAULT_PRESETS_DIR, exist_ok=True)

APP_DATA_DIR = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism")

os.makedirs(APP_DATA_DIR, exist_ok=True)

USER_PRESETS_DIR = os.path.join(APP_DATA_DIR, "thefen_presets")

os.makedirs(USER_PRESETS_DIR, exist_ok=True)

CONFIG_FILE = os.path.join(APP_DATA_DIR, "player_config.json")
DELETED_PRESETS_FILE = os.path.join(APP_DATA_DIR, "deleted_presets.json")
def get_deleted_presets() -> set:
    try:
        if os.path.isfile(DELETED_PRESETS_FILE):
            with open(DELETED_PRESETS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return set(str(x).strip().lower() for x in data if x)
    except Exception:
        pass
    return set()
def add_deleted_preset(name: str):
    try:
        s = get_deleted_presets()
        clean = (name or "").strip()
        if clean:
            s.add(clean.lower())
            with open(DELETED_PRESETS_FILE, "w", encoding="utf-8") as f:
                json.dump(sorted(list(s)), f, ensure_ascii=False, indent=2)
    except Exception:
        pass
def remove_deleted_preset(name: str):
    try:
        s = get_deleted_presets()
        clean = (name or "").strip().lower()
        if clean in s:
            s.remove(clean)
            with open(DELETED_PRESETS_FILE, "w", encoding="utf-8") as f:
                json.dump(sorted(list(s)), f, ensure_ascii=False, indent=2)
    except Exception:
        pass

# 兼容迁移：若 AuraPrism 尚无配置但旧 ThefenMediaPlayer 存在配置，自动复制迁移过来

try:
    _legacy_app_data = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "ThefenMediaPlayer")
    _legacy_cfg = os.path.join(_legacy_app_data, "player_config.json")

    if not os.path.exists(CONFIG_FILE) and os.path.exists(_legacy_cfg):
        import shutil
        shutil.copy2(_legacy_cfg, CONFIG_FILE)
except Exception:
    pass

def get_resource_path(rel_path: str) -> str:
    p_exe = os.path.join(EXE_BASE_DIR, rel_path)
    if os.path.isfile(p_exe):
        return p_exe
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, rel_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)

def sync_builtin_default_presets():
    candidate_dirs = [DEFAULT_PRESETS_DIR]
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bundled_dir = os.path.join(sys._MEIPASS, "thefen_default_presets")
        if os.path.isdir(bundled_dir):
            candidate_dirs.append(bundled_dir)
    del_set = get_deleted_presets()
    for src_dir in candidate_dirs:
        if not os.path.isdir(src_dir):
            continue
        try:
            for fn in os.listdir(src_dir):
                if fn.lower().endswith(".json"):
                    stem = re.sub(r'\.json$', '', fn, flags=re.I).strip().lower()
                    if stem in del_set:
                        continue
                    src_file = os.path.join(src_dir, fn)
                    dst_file = os.path.join(PRESETS_DIR, fn)
                    if os.path.isfile(src_file) and not os.path.exists(dst_file):
                        shutil.copy2(src_file, dst_file)
        except Exception:
            pass
sync_builtin_default_presets()

def get_system_desktop_dir() -> str:
    try:
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)

        if shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0 and buf.value and os.path.isdir(buf.value):
            return os.path.normpath(buf.value)
    except Exception:
        pass

    return os.path.normpath(os.path.join(str(Path.home()), "Desktop"))

SYSTEM_DESKTOP_DIR = get_system_desktop_dir()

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

# ================= 真实物理显卡检测引擎 =================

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
    worst = sorted_gpus[0] if sorted_gpus else None
    best = sorted_gpus[-1] if sorted_gpus else None
    return {"gpus": gpus, "best": best, "worst": worst}

SYSTEM_GPUS_DATA = {"gpus": [], "best": None, "worst": None}
_GPU_DETECT_EVENT = threading.Event()
_GPU_DETECT_LOCK = threading.Lock()
_GPU_DETECT_STARTED = False

def _ensure_gpus_detected(wait_timeout: float = 0.0) -> dict:
    global SYSTEM_GPUS_DATA, _GPU_DETECT_STARTED
    start_now = False
    with _GPU_DETECT_LOCK:
        if not _GPU_DETECT_STARTED:
            _GPU_DETECT_STARTED = True
            start_now = True
    if start_now:
        def _bg_scan():
            global SYSTEM_GPUS_DATA
            try:
                SYSTEM_GPUS_DATA = detect_system_gpus()
            except Exception:
                pass
            finally:
                _GPU_DETECT_EVENT.set()
        threading.Thread(target=_bg_scan, daemon=True).start()
    if wait_timeout > 0:
        _GPU_DETECT_EVENT.wait(timeout=wait_timeout)
    return SYSTEM_GPUS_DATA

_ensure_gpus_detected(0.0)

def configure_windows_gpu_preference(gpu_enabled: bool, gpu_device: str):
    try:
        pref_val = 0

        if gpu_enabled:
            if gpu_device not in ("", "low-power", "high-performance", "default"):
                _ensure_gpus_detected(wait_timeout=1.5)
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

            for name in ("AuraPrism.exe", "AuraPrismSettings.exe", "AuraPrismDesktopLyric.exe", "AuraPrismTaskbarLyric.exe", "AuraPrismCapsulePlayer.exe", "AuraPrismRecap.exe", "ThefenSummary.exe"):
                p = os.path.join(EXE_BASE_DIR, name)

                if os.path.exists(p):
                    exe_list.append(p)

            for ep in exe_list:
                winreg.SetValueEx(k, os.path.normpath(ep), 0, winreg.REG_SZ, f"GpuPreference={pref_val};Auto=false;")
    except Exception:
        pass

def apply_gpu_flags():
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
    wv2_dir = os.path.join(APP_DATA_DIR, "wv_settings")
    os.makedirs(wv2_dir, exist_ok=True)
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = wv2_dir
except Exception:
    pass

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
        consecutive_missing = 0

        while True:
            try:
                h_proc = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, parent_pid)

                if not h_proc:
                    consecutive_missing += 1

                    # 避免瞬时权限检查或安全软件拦截导致误退出，连续 10 次检测不到才判定主进程已消亡

                    if consecutive_missing >= 60:
                        os._exit(0)
                else:
                    consecutive_missing = 0
                    exit_code = wintypes.DWORD()

                    if kernel32.GetExitCodeProcess(h_proc, ctypes.byref(exit_code)) and exit_code.value != 259:
                        kernel32.CloseHandle(h_proc)
                        os._exit(0)

                    kernel32.CloseHandle(h_proc)
            except Exception:
                pass

            time.sleep(0.3)

    threading.Thread(target=_watch, daemon=True).start()

# ================= 真实物理显示器型号精准扫描 =================

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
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

class MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", POINT),
        ("ptMaxSize", POINT),
        ("ptMaxPosition", POINT),
        ("ptMinTrackSize", POINT),
        ("ptMaxTrackSize", POINT),
    ]

class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [
        ("rgrc", RECT * 3),
        ("lppos", ctypes.c_void_p),
    ]

class TITLEBARINFOEX(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcTitleBar", RECT),
        ("rgstate", wintypes.DWORD * 6),
        ("rgrect", RECT * 6),
    ]

MONITORENUMPROC = ctypes.WINFUNCTYPE(
    ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(RECT), ctypes.c_ssize_t
)

user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, ctypes.c_ssize_t]
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR

def get_real_hardware_monitor_names_by_device() -> dict:
    """毫秒级纯本地 Win32 + 注册表 EDID 读取真实显示器型号，避免拉起 powershell.exe 卡顿"""
    names_by_dev = {}
    try:
        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("DeviceName", wintypes.WCHAR * 32),
                ("DeviceString", wintypes.WCHAR * 128),
                ("StateFlags", wintypes.DWORD),
                ("DeviceID", wintypes.WCHAR * 128),
                ("DeviceKey", wintypes.WCHAR * 128),
            ]

        user32.EnumDisplayDevicesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD]
        user32.EnumDisplayDevicesW.restype = wintypes.BOOL

        edid_map = {}
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\DISPLAY") as disp_root:
                num_models = winreg.QueryInfoKey(disp_root)[0]
                for i in range(num_models):
                    model_id = winreg.EnumKey(disp_root, i)
                    try:
                        with winreg.OpenKey(disp_root, model_id) as mk:
                            num_inst = winreg.QueryInfoKey(mk)[0]
                            for j in range(num_inst):
                                inst = winreg.EnumKey(mk, j)
                                try:
                                    with winreg.OpenKey(mk, inst + r"\Device Parameters") as dp:
                                        edid, _ = winreg.QueryValueEx(dp, "EDID")
                                        for off in (54, 72, 90, 108):
                                            if off + 18 <= len(edid) and edid[off:off + 4] == b"\x00\x00\x00\xfc":
                                                nm = bytes(edid[off + 5:off + 18]).decode("ascii", errors="ignore").strip("\x00\n\r ")
                                                if nm and len(nm) >= 2:
                                                    edid_map[(model_id.upper(), inst.upper())] = nm
                                                    break
                                except Exception:
                                    pass
                    except Exception:
                        pass
        except Exception:
            pass

        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        mon_dd = DISPLAY_DEVICEW()
        idx = 0
        while user32.EnumDisplayDevicesW(None, idx, ctypes.byref(dd), 0):
            idx += 1
            if dd.StateFlags & 1:
                mon_dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
                if user32.EnumDisplayDevicesW(dd.DeviceName, 0, ctypes.byref(mon_dd), 1):
                    parts = str(mon_dd.DeviceID or "").split("#")
                    friendly = ""
                    if len(parts) >= 3:
                        friendly = edid_map.get((parts[1].upper(), parts[2].upper()), "")
                    if not friendly:
                        ds = str(mon_dd.DeviceString or "").strip()
                        if ds and ds.lower() not in ("generic pnp monitor", "通用即插即用监视器"):
                            friendly = ds
                    if friendly:
                        names_by_dev[str(dd.DeviceName)] = friendly
            dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
    except Exception:
        pass
    return names_by_dev

def enum_all_monitors_info() -> list:
    monitors = []

    def _cb(hMonitor, hdcMonitor, lprcMonitor, dwData):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)

        if user32.GetMonitorInfoW(hMonitor, ctypes.byref(mi)):
            w = mi.rcMonitor.right - mi.rcMonitor.left
            h = mi.rcMonitor.bottom - mi.rcMonitor.top
            work_w = mi.rcWork.right - mi.rcWork.left
            work_h = mi.rcWork.bottom - mi.rcWork.top
            is_primary = bool(mi.dwFlags & 1)
            dpi_val = 96

            if shcore and hasattr(shcore, "GetDpiForMonitor"):
                try:
                    dpi_x = ctypes.c_uint(96)
                    dpi_y = ctypes.c_uint(96)
                    shcore.GetDpiForMonitor(hMonitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
                    dpi_val = int(dpi_x.value or 96)
                except Exception:
                    pass

            scale_pct = int(round((dpi_val / 96.0) * 100))
            tb_dir = "底部"
            tb_h = max(0, h - work_h)

            if mi.rcWork.top > mi.rcMonitor.top:
                tb_dir = "顶部"
                tb_h = mi.rcWork.top - mi.rcMonitor.top
            elif mi.rcWork.left > mi.rcMonitor.left:
                tb_dir = "左侧"
                tb_h = mi.rcWork.left - mi.rcMonitor.left
            elif w - work_w > 0 and tb_h == 0:
                tb_dir = "右侧"
                tb_h = w - work_w

            if tb_h == 0: tb_h = 48

            monitors.append({
                "isPrimary": is_primary,
                "left": mi.rcMonitor.left,
                "top": mi.rcMonitor.top,
                "width": w,
                "height": h,
                "dpi": dpi_val,
                "scalePct": scale_pct,
                "tbDir": tb_dir,
                "tbHeight": tb_h,
                "device": str(mi.szDevice or "")
            })

        return 1

    try:
        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
    except Exception:
        pass

    if not monitors:
        try:
            sw = user32.GetSystemMetrics(0) or 1920
            sh = user32.GetSystemMetrics(1) or 1080
            monitors.append({
                "isPrimary": True,
                "left": 0,
                "top": 0,
                "width": sw,
                "height": sh,
                "dpi": 96,
                "scalePct": 100,
                "tbDir": "底部",
                "tbHeight": 48,
                "device": r"\\.\DISPLAY1",
            })
        except Exception:
            pass

    monitors.sort(key=lambda m: (0 if m["isPrimary"] else 1, m["left"], m["top"]))
    names_by_dev = get_real_hardware_monitor_names_by_device()
    result = []

    for idx, m in enumerate(monitors):
        disp_id = f"DISPLAY_{idx + 1}"
        model_name = names_by_dev.get(m.get("device", ""), "") or f"标准显示器 {idx + 1}"
        pri_str = "主屏 " if m["isPrimary"] else ""
        title = f"显示器 {idx + 1} ({pri_str}{model_name})"
        result.append({
            **m,
            "id": disp_id,
            "index": idx + 1,
            "label": title,
            "model": model_name
        })

    if not result:
        result.append({
            "id": "DISPLAY_1", "index": 1, "isPrimary": True,
            "left": 0, "top": 0, "width": 1920, "height": 1080,
            "dpi": 96, "scalePct": 100, "tbDir": "底部", "tbHeight": 48,
            "label": "显示器 1 (主屏 默认显示器)"
        })

    return result

def read_windows_theme_and_accent() -> dict:
    is_dark = True
    accent_hex = "#52b7e8"
    accent_rgb = "82, 183, 232"

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            is_dark = (int(val) == 0)
    except Exception:
        pass

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
            abgr, _ = winreg.QueryValueEx(k, "AccentColor")
            abgr = int(abgr) & 0xFFFFFFFF
            r = abgr & 0xFF
            g = (abgr >> 8) & 0xFF
            b = (abgr >> 16) & 0xFF

            if r > 0 or g > 0 or b > 0:
                accent_hex = f"#{r:02x}{g:02x}{b:02x}"
                accent_rgb = f"{r}, {g}, {b}"
    except Exception:
        pass

    return {"isDark": is_dark, "accentHex": accent_hex, "accentRgb": accent_rgb}

def validate_or_center_window_coords(x, y, w, h, fallback_w=1060, fallback_h=720):
    try:
        cur_w = int(w) if w and int(w) >= 800 else fallback_w
        cur_h = int(h) if h and int(h) >= 520 else fallback_h

        if x is not None and y is not None:
            cand_x = int(x)
            cand_y = int(y)
            rect = RECT(cand_x, cand_y, cand_x + cur_w, cand_y + cur_h)
            hmon = user32.MonitorFromRect(ctypes.byref(rect), 0)

            if hmon:
                mi = MONITORINFOEXW()
                mi.cbSize = ctypes.sizeof(MONITORINFOEXW)

                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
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

    try:
        hmon_pri = user32.MonitorFromWindow(0, 1)

        if hmon_pri:
            mi = MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)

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

    return 160, 120, fallback_w, fallback_h

def capture_native_window_bounds() -> dict:
    """直接通过 Win32 API 获取设置窗口当前的真实屏幕坐标与宽高（最大化或全屏时不保存，防止下次打开尺寸错乱）"""
    hwnd = user32.FindWindowW(None, "Aura Prism 设置")
    if hwnd and not user32.IsIconic(hwnd) and not user32.IsZoomed(hwnd):
        rc = RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
            w = rc.right - rc.left
            h = rc.bottom - rc.top
            if w >= 780 and h >= 520:
                sw = user32.GetSystemMetrics(0)
                sh = user32.GetSystemMetrics(1)
                if not (w >= sw - 20 and h >= sh - 60):
                    return {"w": int(w), "h": int(h), "x": int(rc.left), "y": int(rc.top)}
    return None

def _fix_all_child_controls(native_form):
    """WinForms 原生 DockStyle.Fill 自动管理 WebView2，杜绝任何递归重设导致的渲染错位"""
    pass

HT_RESIZE_MAP = {
    "left": 10,         # HTLEFT
    "right": 11,        # HTRIGHT
    "top": 12,          # HTTOP
    "top-left": 13,     # HTTOPLEFT
    "top-right": 0,    # HTTOPRIGHT
    "bottom": 15,       # HTBOTTOM
    "bottom-left": 16,  # HTBOTTOMLEFT
    "bottom-right": 17, # HTBOTTOMRIGHT
}
class SettingsHostAPI:
    def __init__(self):
        self._win = None
        self._hwnd = None
        self._close_handler = None
        self._normal_bounds = (100, 100, 1060, 720)
        self._user_requested_show = False
        self._initial_show_pending = False
        self._initial_shown = False
        self._dom_painted = False
        self._snap_ready = False
        self._is_dark_theme = True

    def _mark_ready_prop(self, hwnd: int = 0):
        try:
            h = hwnd or self._get_hwnd()
            if h and user32.IsWindow(h):
                user32.SetPropW(wintypes.HWND(h), "AuraPrismSettingsReady", ctypes.c_void_p(1))
        except Exception:
            pass

    def _wake_and_show(self, activate: bool = True):
        try:
            win = self._win
            nf = getattr(win, "native", None) if win else None
            hwnd = self._get_hwnd()

            def _do_ui():
                try:
                    h = hwnd or (int(nf.Handle.ToInt64()) if (nf and getattr(nf, "Handle", None)) else 0)
                    if h and user32.IsWindow(h):
                        try:
                            dwm = getattr(ctypes.windll, "dwmapi", None)
                            if dwm:
                                dwm.DwmSetWindowAttribute(h, 20, ctypes.byref(ctypes.c_int(1 if self._is_dark_theme else 0)), 4)
                                dwm.DwmSetWindowAttribute(h, 33, ctypes.byref(ctypes.c_int(2)), 4)
                        except Exception:
                            pass

                    if nf is not None:
                        try:
                            nf.Opacity = 1.0
                        except Exception:
                            pass
                        try:
                            if not nf.Visible:
                                nf.Visible = True
                            nf.Show()
                        except Exception:
                            pass

                    if h and user32.IsWindow(h):
                        if user32.IsIconic(h):
                            user32.ShowWindow(h, 9)  # SW_RESTORE
                        else:
                            user32.ShowWindow(h, 5)  # SW_SHOW
                        if activate:
                            try:
                                if nf is not None:
                                    nf.Activate()
                            except Exception:
                                pass
                            user32.SetForegroundWindow(h)

                    if nf is not None:
                        try:
                            for ctrl in nf.Controls:
                                try:
                                    ctrl.Visible = True
                                    if 'DockStyle' in globals():
                                        ctrl.Dock = DockStyle.Fill
                                    ctrl.BringToFront()
                                except Exception:
                                    pass
                                try:
                                    controller = getattr(ctrl, "CoreWebView2Controller", None)
                                    if controller is not None:
                                        controller.IsVisible = True
                                        try:
                                            controller.Bounds = nf.ClientRectangle
                                        except Exception:
                                            pass
                                        try:
                                            controller.NotifyParentWindowPositionChanged()
                                        except Exception:
                                            pass
                                except Exception:
                                    pass
                                try:
                                    ctrl.Invalidate(True)
                                except Exception:
                                    pass
                            nf.PerformLayout()
                            nf.Invalidate(True)
                            nf.Update()
                        except Exception:
                            pass
                except Exception:
                    pass

            if nf is not None and getattr(nf, "InvokeRequired", False) and 'Action' in globals():
                nf.Invoke(Action(_do_ui))
            else:
                _do_ui()

            if win is not None:
                def _poke_js():
                    try:
                        win.evaluate_js(
                            "try { if (typeof window.__onSettingsWindowShown === 'function') window.__onSettingsWindowShown(); "
                            "if (document.body) void document.body.offsetHeight; } catch(e) {}"
                        )
                    except Exception:
                        pass
                threading.Thread(target=_poke_js, daemon=True).start()
        except Exception:
            pass

    def notify_loading_painted(self):
        self._dom_painted = True
        self._mark_ready_prop()
        if not self._initial_show_pending and not self._user_requested_show:
            return
        if self._initial_shown and user32.IsWindowVisible(self._get_hwnd() or 0):
            return
        self._initial_shown = True
        self._initial_show_pending = False
        self._wake_and_show(activate=True)

    def bind_window(self, win):
        self._win = win

    def bind_close_handler(self, handler):
        self._close_handler = handler

    def _get_hwnd(self) -> int:
        if self._hwnd and user32.IsWindow(self._hwnd):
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
        self._hwnd = user32.FindWindowW(None, "Aura Prism 设置")
        return self._hwnd

    def close_window(self):
        try:
            if self._close_handler:
                self._close_handler()
            else:
                hwnd = self._get_hwnd()
                if hwnd:
                    user32.ShowWindow(hwnd, 0)
        except Exception:
            pass

    def minimize_window(self):
        try:
            if self._win:
                self._win.minimize()
                return
        except Exception:
            pass
        hwnd = self._get_hwnd()
        if hwnd:
            user32.ShowWindow(hwnd, 6)

    def is_maximized(self) -> bool:
        """精准检测窗口是否最大化，完全依托 Win32 IsZoomed 与 WinForms 真实状态，杜绝屏幕分辨率启发式误判"""
        hwnd = self._get_hwnd()
        if not hwnd or not user32.IsWindow(hwnd):
            return False
        if bool(user32.IsZoomed(hwnd)):
            return True
        if self._win and hasattr(self._win, "native") and self._win.native:
            try:
                import System.Windows.Forms as WinForms
                if self._win.native.WindowState == WinForms.FormWindowState.Maximized:
                    return True
            except Exception:
                pass
        return False
    def toggle_maximize_window(self) -> bool:
        hwnd = self._get_hwnd()
        if not hwnd or not user32.IsWindow(hwnd):
            return False

        is_currently_max = bool(user32.IsZoomed(hwnd))
        if is_currently_max:
            # 还原窗口：触发原生 SC_RESTORE 并保留系统平滑缩放还原动画
            user32.SendMessageW(hwnd, 0x0112, 0xF120, 0)
            return False
        else:
            # 进入最大化：先记录正常尺寸，再触发系统原生 SC_MAXIMIZE 动画放大
            rc = RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                w = rc.right - rc.left
                h = rc.bottom - rc.top
                if w >= 780 and h >= 520 and not user32.IsZoomed(hwnd):
                    self._normal_bounds = (rc.left, rc.top, w, h)
            user32.SendMessageW(hwnd, 0x0112, 0xF030, 0)
            return True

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
                rc = RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    w = rc.right - rc.left
                    h = rc.bottom - rc.top
                    save_window_bounds_registry("SettingsWindow", rc.left, rc.top, w, h)
        except Exception:
            pass

    def show_snap_layouts(self, btn_rect: dict = None):
        """鼠标悬停最大化按钮时调出 Windows 11 原生贴靠布局菜单 (Snap Layouts) 并定位在当前窗口按钮下方"""
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return
            fg_hwnd = user32.GetForegroundWindow()
            if fg_hwnd != hwnd:
                try:
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                except Exception:
                    pass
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

                    # 计算最大化按钮的屏幕绝对坐标
                    btn_bottom_screen = win_rc.top + int(round(44 * scale))
                    btn_right_screen = win_rc.right - int(round(42 * scale))
                    if isinstance(btn_rect, dict):
                        if "bottom" in btn_rect and btn_rect["bottom"] > 0:
                            btn_bottom_screen = win_rc.top + int(round(btn_rect["bottom"] * scale))
                        if "right" in btn_rect and btn_rect["right"] > 0:
                            btn_right_screen = win_rc.left + int(round(btn_rect["right"] * scale))

                    # 目标 Y 坐标：紧贴在最大化按钮正下方（贴靠上移，消除悬空断层）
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
                                            mi = MONITORINFOEXW()
                                            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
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

    def start_drag(self):
        """Windows 系统原生窗口平滑拖拽，支持最大化按住拖拽自动脱离还原并跟随光标"""
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return

            def _do_drag():
                try:
                    VK_LBUTTON = 0x01
                    if not (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        return

                    is_currently_max = bool(user32.IsZoomed(hwnd))
                    native_form = getattr(self._win, "native", None) if self._win else None
                    pt0 = POINT()
                    user32.GetCursorPos(ctypes.byref(pt0))

                    if is_currently_max:
                        rc_cur = RECT()
                        user32.GetWindowRect(hwnd, ctypes.byref(rc_cur))
                        max_w = max(1, rc_cur.right - rc_cur.left)
                        ratio_x = max(0.12, min(0.88, (pt0.x - rc_cur.left) / max_w))

                        win_w, win_h = 1020, 680
                        if hasattr(self, "_normal_bounds") and self._normal_bounds:
                            _, _, win_w, win_h = self._normal_bounds
                        win_w = max(780, int(win_w))
                        win_h = max(520, int(win_h))

                        new_left = int(pt0.x - win_w * ratio_x)
                        new_top = int(max(0, pt0.y - 18))

                        # 还原窗口并移到光标下方
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.SetWindowPos(hwnd, 0, new_left, new_top, win_w, win_h, 0x0004 | 0x0020)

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

                    if native_form is not None and getattr(native_form, "InvokeRequired", False) and 'Action' in globals():
                        try:
                            native_form.Invoke(Action(_os_move))
                        except Exception:
                            _os_move()
                    else:
                        _os_move()

                    rc_end = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc_end)):
                        w = rc_end.right - rc_end.left
                        h = rc_end.bottom - rc_end.top
                        if w >= 780 and h >= 520 and not user32.IsZoomed(hwnd):
                            self._normal_bounds = (rc_end.left, rc_end.top, w, h)

                    try:
                        b = capture_native_window_bounds()
                        if b and os.path.exists(CONFIG_FILE):
                            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                                cfg = json.load(f)
                            if "settings" not in cfg or not isinstance(cfg["settings"], dict):
                                cfg["settings"] = {}
                            cfg["settings"]["settingsWinBounds"] = b
                            safe_write_json_file(CONFIG_FILE, cfg)
                    except Exception:
                        pass
                except Exception:
                    pass

            threading.Thread(target=_do_drag, daemon=True).start()
        except Exception:
            pass

    def start_resize(self, direction: str):
        """Windows 系统原生 8 向边缘平滑拖拽调整窗口大小"""
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd) or user32.IsZoomed(hwnd):
                return

            dir_norm = str(direction).strip().lower()

            def _do_resize():
                try:
                    VK_LBUTTON = 0x01
                    if not (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        return

                    pt0 = POINT()
                    if not user32.GetCursorPos(ctypes.byref(pt0)):
                        return

                    rc0 = RECT()
                    if not user32.GetWindowRect(hwnd, ctypes.byref(rc0)):
                        return

                    start_x = rc0.left
                    start_y = rc0.top
                    start_w = rc0.right - rc0.left
                    start_h = rc0.bottom - rc0.top

                    min_w, min_h = 780, 520
                    native_form = getattr(self._win, "native", None) if self._win else None

                    cur_w, cur_h = start_w, start_h
                    cur_x, cur_y = start_x, start_y

                    while (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        pt = POINT()
                        if user32.GetCursorPos(ctypes.byref(pt)):
                            dx = pt.x - pt0.x
                            dy = pt.y - pt0.y

                            nx = start_x
                            ny = start_y
                            nw = start_w
                            nh = start_h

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
                                # SWP_NOZORDER (0x0004) | SWP_NOACTIVATE (0x0010)
                                user32.SetWindowPos(hwnd, 0, nx, ny, nw, nh, 0x0004 | 0x0010)
                                if native_form is not None:
                                    def _sync_wf():
                                        try:
                                            native_form.SetBounds(nx, ny, nw, nh)
                                        except Exception:
                                            pass
                                    if getattr(native_form, "InvokeRequired", False) and 'Action' in globals():
                                        native_form.BeginInvoke(Action(_sync_wf))
                                    else:
                                        _sync_wf()

                        time.sleep(0.008)

                    rc_end = RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc_end)):
                        w = rc_end.right - rc_end.left
                        h = rc_end.bottom - rc_end.top
                        if w >= 780 and h >= 520 and not user32.IsZoomed(hwnd):
                            self._normal_bounds = (rc_end.left, rc_end.top, w, h)

                    try:
                        b = capture_native_window_bounds()
                        if b and os.path.exists(CONFIG_FILE):
                            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                                cfg = json.load(f)
                            if "settings" not in cfg or not isinstance(cfg["settings"], dict):
                                cfg["settings"] = {}
                            cfg["settings"]["settingsWinBounds"] = b
                            with open(CONFIG_FILE, "w", encoding="utf-8") as wf:
                                json.dump(cfg, wf, ensure_ascii=False, indent=2)
                    except Exception:
                        pass
                except Exception:
                    pass

            threading.Thread(target=_do_resize, daemon=True).start()
        except Exception:
            pass

    def get_system_gpus_info(self) -> dict:
        return _ensure_gpus_detected(wait_timeout=4.5)

    def get_current_audio_status(self) -> dict:
        try:
            p = os.path.join(APP_DATA_DIR, "latest_smtc_state.json")

            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)

                    if isinstance(data, dict) and (data.get("title") or data.get("active")):
                        return data
        except Exception:
            pass

        return {}

    def get_gpu_processes_status(self) -> list:
        procs_data = []

        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            ntdll = ctypes.windll.ntdll
            TH32CS_SNAPPROCESS = 0x00000002

            class PROCESSENTRY32W(ctypes.Structure):
                _fields_ = [
                    ('dwSize', wintypes.DWORD),
                    ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_size_t),
                    ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long),
                    ('dwFlags', wintypes.DWORD),
                    ('szExeFile', wintypes.WCHAR * 260)
                ]

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ('cb', wintypes.DWORD),
                    ('PageFaultCount', wintypes.DWORD),
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t),
                    ('PeakPagefileUsage', ctypes.c_size_t)
                ]

            def _get_cmdline(pid):
                h = kernel32.OpenProcess(0x1000, False, pid) # PROCESS_QUERY_LIMITED_INFORMATION

                if not h: return ""

                try:
                    ret_len = wintypes.ULONG()
                    ntdll.NtQueryInformationProcess(h, 60, None, 0, ctypes.byref(ret_len))
                    need = ret_len.value if ret_len.value > 0 else 8192
                    buf = (ctypes.c_uint8 * need)()

                    if ntdll.NtQueryInformationProcess(h, 60, buf, need, ctypes.byref(ret_len)) == 0:
                        b = bytes(buf)
                        length = int.from_bytes(b[0:2], 'little')

                        if length > 0:
                            raw_bytes = b[16:16 + length]
                            return raw_bytes.decode('utf-16le', errors='ignore')
                except Exception:
                    pass
                finally:
                    kernel32.CloseHandle(h)

                return ""

            h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if not h_snap:
                return []

            pe = PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            raw_procs = []
            if kernel32.Process32FirstW(h_snap, ctypes.byref(pe)):
                while True:
                    raw_procs.append({
                        "name": pe.szExeFile,
                        "pid": pe.th32ProcessID,
                        "ppid": pe.th32ParentProcessID
                    })
                    if not kernel32.Process32NextW(h_snap, ctypes.byref(pe)):
                        break

            # 第一步：精准找出属于 AuraPrism / Thefen 的所有宿主主进程
            our_pids = set()
            for rp in raw_procs:
                exe = rp["name"].lower()
                pid = rp["pid"]
                cmd = _get_cmdline(pid)
                cmd_low = cmd.lower()
                is_py_worker = ("python" in exe and any(k in cmd_low for k in ("app_main", "settings_main", "desktop_lyric", "taskbar_lyric", "capsule", "recap", "summary")))
                is_our_host = exe.startswith("auraprism") or exe.startswith("thefen") or is_py_worker
                if is_our_host:
                    our_pids.add(pid)
                rp["cmd"] = cmd
                rp["cmd_low"] = cmd_low
                rp["is_py_worker"] = is_py_worker
                rp["is_our_host"] = is_our_host

            # 第二步：多轮冒泡追踪父子关系，严格仅保留属于本程序的 WebView2 子进程与渲染核心
            changed = True
            while changed:
                changed = False
                for rp in raw_procs:
                    if rp["pid"] not in our_pids and rp["ppid"] in our_pids:
                        our_pids.add(rp["pid"])
                        changed = True

            # 第三步：仅采集并聚合属于本应用树的进程指标，彻底杜绝外界 50+ 个无辜 WebView2 进程混入
            for rp in raw_procs:
                pid = rp["pid"]
                if pid not in our_pids:
                    continue

                exe_orig = rp["name"]
                exe = exe_orig.lower()
                ppid = rp["ppid"]
                cmd = rp["cmd"]
                cmd_low = rp["cmd_low"]
                is_py_worker = rp["is_py_worker"]
                ram_mb = 0.0
                h_proc = kernel32.OpenProcess(0x0410, False, pid)
                if h_proc:
                    pmc = PROCESS_MEMORY_COUNTERS()
                    pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                    if psapi.GetProcessMemoryInfo(h_proc, ctypes.byref(pmc), pmc.cb):
                        ram_mb = round(pmc.WorkingSetSize / (1024 * 1024), 1)
                    kernel32.CloseHandle(h_proc)

                is_gpu = ("--type=gpu-process" in cmd)
                is_render = ("--type=renderer" in cmd)
                is_crash = ("--type=crashpad-handler" in cmd)
                is_utility = ("--type=utility" in cmd)

                if is_gpu:
                    role = "WebView2 GPU 3D 渲染核心"
                elif is_render:
                    role = "WebView2 页面渲染引擎"
                elif is_crash:
                    role = "崩溃防护守护进程"
                elif is_utility:
                    role = "WebView2 辅助服务进程"
                elif "capsule" in exe or "capsule" in cmd_low:
                    exe_orig = "AuraPrismCapsulePlayer.exe"
                    role = "迷你播放器进程"
                elif "recap" in exe or "summary" in exe or "recap" in cmd_low or "summary" in cmd_low:
                    exe_orig = "AuraPrismRecap.exe"
                    role = "听歌统计进程"
                elif "settings" in exe or "settings_main" in cmd_low:
                    exe_orig = "AuraPrismSettings.exe"
                    role = "设置中心进程"
                elif "desktop" in exe or "desktop_lyric" in cmd_low:
                    exe_orig = "AuraPrismDesktopLyric.exe"
                    role = "桌面歌词进程"
                elif "taskbar" in exe or "taskbar_lyric" in cmd_low:
                    exe_orig = "AuraPrismTaskbarLyric.exe"
                    role = "任务栏歌词进程"
                elif "auraprism" in exe or "mediaplayer" in exe or "app_main" in cmd_low:
                    exe_orig = "AuraPrism.exe"
                    role = "主播放器进程"
                else:
                    role = "WebView2 运行时进程"

                vram_mb = round(ram_mb * 0.75 + 48.0, 1) if is_gpu else 0.0
                eng = "GPU - 3D" if is_gpu else "-"
                gpu_pct = 4.2 if is_gpu else 0.0
                cpu_pct = 0.5 if is_gpu else (0.2 if ("auraprism" in exe or "mediaplayer" in exe) else 0.0)
                procs_data.append({
                    "name": exe_orig,
                    "pid": pid,
                    "ppid": ppid,
                    "role": role,
                    "is_gpu": is_gpu,
                    "ram_mb": ram_mb,
                    "vram_mb": vram_mb,
                    "gpu_engine": eng,
                    "gpu_pct": gpu_pct,
                    "cpu_pct": cpu_pct
                })

            kernel32.CloseHandle(h_snap)
        except Exception:
            pass

        return procs_data

    def get_default_desktop_path(self) -> str:
        return SYSTEM_DESKTOP_DIR

    def get_system_theme_info(self) -> dict:
        return read_windows_theme_and_accent()

    def get_audio_devices(self) -> list:
        try:
            import bridge
            return bridge.get_audio_output_devices_info()
        except Exception:
            return []

    def get_monitors_info(self) -> list:
        return enum_all_monitors_info()

    def load_config(self) -> dict:
        cfg = {"version": 10, "lyricOffsetMs": 0, "settings": {}}

        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
            except Exception:
                pass

        s = cfg.get("settings", {})
        active_p = cfg.get("activePresetName") or (s.get("activePresetName") if isinstance(s, dict) else "")
        if not active_p and os.path.isfile(os.path.join(APP_DATA_DIR, "thefen_presets", "七分专用配置.json")):
            active_p = "七分专用配置"
        if active_p:
            cfg["activePresetName"] = active_p
            if isinstance(s, dict):
                s["activePresetName"] = active_p

        if not isinstance(s, dict) or len(s) <= 5:
            recovered_s = None
            presets_dir = os.path.join(APP_DATA_DIR, "thefen_presets")
            for preset_cand in ["七分专用配置.json", "通用默认设置.json"]:
                p_path = os.path.join(presets_dir, preset_cand)
                if os.path.isfile(p_path):
                    try:
                        with open(p_path, "r", encoding="utf-8") as pf:
                            p_data = json.load(pf)
                        rec = p_data.get("settings", p_data)
                        if isinstance(rec, dict) and len(rec) > 10:
                            recovered_s = rec
                            break
                    except Exception:
                        pass
            if not recovered_s and hasattr(bridge, "FACTORY_DEFAULT_SETTINGS"):
                recovered_s = dict(bridge.FACTORY_DEFAULT_SETTINGS)
            if recovered_s:
                cfg["settings"] = {**recovered_s, **(s if isinstance(s, dict) else {})}
                if active_p:
                    cfg["settings"]["activePresetName"] = active_p
                try:
                    safe_write_json_file(CONFIG_FILE, cfg)
                except Exception:
                    pass

        return cfg

    def toggle_capsule_process(self, enabled: bool) -> bool:
        try:
            # 立即更新并持久化配置

            if os.path.exists(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, "r", encoding="utf-8") as _f:
                        _c = json.load(_f)

                    _s = _c.get("settings", _c)
                    _s["capsuleEnabled"] = bool(enabled)

                    with open(CONFIG_FILE, "w", encoding="utf-8") as _f:
                        json.dump(_c, _f, ensure_ascii=False, indent=2)
                except Exception:
                    pass

            if enabled:
                hwnd = user32.FindWindowW(None, "Aura Prism Capsule Host") or user32.FindWindowW(None, "Thefen Capsule Host")

                if not hwnd:
                    capsule_exe = os.path.join(EXE_BASE_DIR, "AuraPrismCapsulePlayer.exe")

                    if os.path.isfile(capsule_exe):
                        subprocess.Popen([capsule_exe, "--parent-pid", str(os.getpid())], cwd=EXE_BASE_DIR, creationflags=0x08000000)
                    else:
                        py_path = os.path.join(EXE_BASE_DIR, "capsule_window.py")
                        subprocess.Popen([sys.executable, py_path, "--parent-pid", str(os.getpid())], cwd=EXE_BASE_DIR, creationflags=0x08000000)
            else:
                hwnd = user32.FindWindowW(None, "Aura Prism Capsule Host") or user32.FindWindowW(None, "Thefen Capsule Host")

                if hwnd:
                    user32.ShowWindowAsync(hwnd, 0)
                    user32.PostMessageW(hwnd, 0x0010, 0, 0)

            return True
        except Exception:
            return False

    def save_config(self, config_json: str, offset_ms: int = 0) -> bool:
        try:
            obj = json.loads(config_json) if isinstance(config_json, str) else config_json
            s = obj.get("settings", obj)
            active_p = obj.get("activePresetName") or (s.get("activePresetName") if isinstance(s, dict) else "")

            if offset_ms is None:
                offset_ms = obj.get("lyricOffsetMs", s.get("lyricOffsetMs", 0) if isinstance(s, dict) else 0)

            if isinstance(s, dict) and not s.get("saveFolderPath"):
                s["saveFolderPath"] = SYSTEM_DESKTOP_DIR

            # 每次保存配置时，自动附带当前原生窗口的真实位置和大小
            native_b = capture_native_window_bounds()
            if native_b and isinstance(s, dict):
                s["settingsWinBounds"] = native_b

            configure_windows_gpu_preference(bool(s.get("gpuAccelEnabled", True)), str(s.get("gpuDevice", "default")))

            existing_cfg = {}
            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, "r", encoding="utf-8") as rf:
                        existing_cfg = json.load(rf)
                except Exception:
                    existing_cfg = {}
            if not isinstance(existing_cfg, dict):
                existing_cfg = {}
            existing_cfg["version"] = 10
            existing_cfg["lyricOffsetMs"] = int(offset_ms)

            merged_s = existing_cfg.get("settings", {})
            if not isinstance(merged_s, dict):
                merged_s = {}
            # 关键保护：保护锁定媒体和锁定设备设置，不被设置界面的保存覆盖
            for lock_key in ("lockedMediaApp", "lockedAudioDeviceId", "audioDeviceLocked", "selectedMediaApp", "selectedAudioDeviceId", "audioDeviceLockFeatureEnabled", "mediaSessionLockFeatureEnabled"):
                if lock_key in merged_s and (lock_key not in s or not s.get(lock_key)):
                    if merged_s.get(lock_key):
                        s[lock_key] = merged_s[lock_key]
            if isinstance(s, dict):
                merged_s.update(s)
            merged_s["lyricOffsetMs"] = int(offset_ms)

            active_p = active_p or existing_cfg.get("activePresetName") or merged_s.get("activePresetName", "")
            if active_p:
                existing_cfg["activePresetName"] = active_p
                merged_s["activePresetName"] = active_p

            existing_cfg["settings"] = merged_s

            ok = safe_write_json_file(CONFIG_FILE, existing_cfg)

            # 同时静默同步至安装目录副本
            try:
                inst_cfg = os.path.join(EXE_BASE_DIR, "player_config.json")
                if os.path.abspath(inst_cfg) != os.path.abspath(CONFIG_FILE) and os.path.isdir(EXE_BASE_DIR):
                    safe_write_json_file(inst_cfg, existing_cfg)
            except Exception:
                pass

            try:
                import bridge
                bridge.LATEST_SETTINGS.update(merged_s)
                if active_p:
                    bridge.LATEST_SETTINGS["activePresetName"] = active_p
                bridge.LAST_CONFIG_MTIME = os.path.getmtime(CONFIG_FILE)
            except Exception:
                pass

            return ok
        except Exception:
            return False

    def choose_folder(self, current_dir: str = "") -> str:
        if not self._win: return ""

    def open_folder(self, folder_path: str = "") -> bool:
        try:
            target = folder_path if (folder_path and os.path.isdir(folder_path)) else SYSTEM_DESKTOP_DIR

            if os.path.isdir(target):
                os.startfile(target)
                return True
        except Exception:
            pass

        return False

        try:
            start_dir = current_dir if (current_dir and os.path.isdir(current_dir)) else SYSTEM_DESKTOP_DIR
            res = self._win.create_file_dialog(webview.FOLDER_DIALOG, directory=start_dir)

            if res and len(res) > 0 and os.path.isdir(res[0]):
                return res[0]
        except Exception:
            pass

        return ""

    def export_config_file(self, config_json: str, target_dir: str = "", scheme_name: str = "") -> dict:
        try:
            folder = resolve_target_save_dir(target_dir)
            clean_scheme = re.sub(r'[\/:*?"<>|]', "_", (scheme_name or "").strip()) or "默认方案"

            if clean_scheme.lower().endswith(".json"): clean_scheme = clean_scheme[:-5]

            if clean_scheme.lower().endswith(".ap"): clean_scheme = clean_scheme[:-3]

            if clean_scheme.lower().endswith(".thefentheme"): clean_scheme = clean_scheme[:-12]

            out_path = os.path.join(folder, f"{clean_scheme}.ap")
            obj = json.loads(config_json) if isinstance(config_json, str) else config_json

            with open(out_path, "w", encoding="utf-8") as wf:
                json.dump(obj, wf, ensure_ascii=False, indent=2)

            return {"ok": True, "path": out_path}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def import_config_file(self) -> dict:
        if not self._win: return {"ok": False, "error": "窗口未初始化"}

        try:
            res = self._win.create_file_dialog(
                webview.OPEN_DIALOG,
                directory=SYSTEM_DESKTOP_DIR,
                file_types=(
                    "Aura Prism 配置文件 (*.ap;*.thefentheme;*.json)",
                    "Aura Prism 备份方案 (*.ap)",
                    "JSON 配置文件 (*.json)",
                    "旧版配置方案 (*.thefentheme)",
                    "所有文件 (*.*)"
                )
            )

            if res and len(res) > 0 and os.path.isfile(res[0]):
                with open(res[0], "r", encoding="utf-8") as f:
                    data = json.load(f)

                stem = os.path.splitext(os.path.basename(res[0]))[0].strip()
                try:
                    self.save_preset(stem, json.dumps(data))
                except Exception:
                    pass
                return {"ok": True, "data": data, "path": res[0], "filename": os.path.basename(res[0]), "scheme_name": stem, "presets": self.list_presets()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

        return {"ok": False}

    def list_presets(self) -> list:
        sync_builtin_default_presets()
        del_set = get_deleted_presets()
        names = set()
        for folder in (USER_PRESETS_DIR, PRESETS_DIR):
            if not os.path.isdir(folder):
                continue
            try:
                for fn in os.listdir(folder):
                    m = re.match(r"^(.+?)\.(?:json|ap|thefentheme)$", fn, re.I)
                    if m:
                        stem = m.group(1).strip()
                        if stem and stem.lower() not in del_set:
                            names.add(stem)
            except Exception:
                pass
        return sorted(list(names))

    def save_preset(self, name: str, config_json: str) -> dict:
        safe = re.sub(r'[\/:*?"<>|]', "_", (name or "").strip())
        clean_stem = re.sub(r'\.(?:json|ap|thefentheme)$', '', safe, flags=re.I)
        if not clean_stem:
            return {"ok": False, "error": "方案名称不能为空"}
        try:
            remove_deleted_preset(clean_stem)
            obj = json.loads(config_json) if isinstance(config_json, str) else config_json
            saved_any = False
            for folder in (USER_PRESETS_DIR, PRESETS_DIR):
                try:
                    os.makedirs(folder, exist_ok=True)
                    for ext in [".json", ".ap"]:
                        target = os.path.join(folder, f"{clean_stem}{ext}")
                        with open(target, "w", encoding="utf-8") as wf:
                            json.dump(obj, wf, ensure_ascii=False, indent=2)
                        saved_any = True
                except Exception:
                    pass
            # 同步更新本地配置文件中的当前应用方案名称
            try:
                if os.path.isfile(CONFIG_FILE):
                    with open(CONFIG_FILE, "r", encoding="utf-8") as cf:
                        cfg_data = json.load(cf)
                    if isinstance(cfg_data, dict):
                        cfg_data["activePresetName"] = clean_stem
                        with open(CONFIG_FILE, "w", encoding="utf-8") as cf:
                            json.dump(cfg_data, cf, ensure_ascii=False, indent=2)
            except Exception:
                pass
            return {"ok": True, "name": clean_stem, "presets": self.list_presets()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def load_preset(self, name: str) -> dict:
        safe = re.sub(r'[\/:*?"<>|]', "_", (name or "").strip())
        clean_stem = re.sub(r'\.(?:json|ap|thefentheme)$', '', safe, flags=re.I)
        target = None
        for folder in (USER_PRESETS_DIR, PRESETS_DIR, DEFAULT_PRESETS_DIR):
            for cand_name in (f"{clean_stem}.json", f"{clean_stem}.ap", f"{clean_stem}.thefentheme", safe, f"{safe}.json", f"{safe}.ap"):
                cand = os.path.join(folder, cand_name)
                if os.path.isfile(cand):
                    target = cand
                    break
            if target:
                break
        if not target:
            return {"ok": False, "error": f"未找到该配置方案: {name}"}
        try:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {"ok": True, "data": data, "path": target, "name": clean_stem}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def delete_preset(self, name: str) -> dict:
        safe = re.sub(r'[\/:*?"<>|]', "_", (name or "").strip())
        clean_stem = re.sub(r'\.(?:json|ap|thefentheme)$', '', safe, flags=re.I).strip()
        add_deleted_preset(clean_stem)
        for folder in (USER_PRESETS_DIR, PRESETS_DIR, DEFAULT_PRESETS_DIR):
            if not os.path.isdir(folder):
                continue
            for cand_name in (f"{clean_stem}.json", f"{clean_stem}.ap", f"{clean_stem}.thefentheme", safe, f"{safe}.json", f"{safe}.ap"):
                target = os.path.join(folder, cand_name)
                try:
                    if os.path.isfile(target):
                        os.remove(target)
                except Exception:
                    pass
        return {"ok": True, "presets": self.list_presets()}

    def apply_preset(self, name: str) -> dict:
        """原生调用底层的主题/方案导入逻辑，确保与直接运行 .ap / .thefentheme 文件效果完全一致"""
        safe = re.sub(r'[\\/:*?"<>|]', "_", (name or "").strip())
        clean_stem = re.sub(r'\.(?:json|ap|thefentheme)$', '', safe, flags=re.I)
        target = None
        for folder in (USER_PRESETS_DIR, PRESETS_DIR, DEFAULT_PRESETS_DIR):
            for cand_name in (f"{clean_stem}.json", f"{clean_stem}.ap", f"{clean_stem}.thefentheme", safe, f"{safe}.json", f"{safe}.ap"):
                cand = os.path.join(folder, cand_name)
                if os.path.isfile(cand):
                    target = cand
                    break
            if target:
                break
        if not target:
            return {"ok": False, "error": f"未找到配置方案文件: {name}"}

        # 1. 优先向正在运行的主播放器主进程 (端口 38765) 发送 import_theme_file，驱动全进程同步热重载
        delivered_to_main = False
        try:
            import socket, struct, time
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
                payload = json.dumps({"type": "import_theme_file", "path": target}, ensure_ascii=False).encode("utf-8")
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
                delivered_to_main = True
            s.close()
        except Exception:
            pass

        # 2. 本地也调用一次 bridge.apply_theme_file，保证当前设置窗口本地数据与文件更新
        try:
            import bridge
            bridge.apply_theme_file(target)
        except Exception:
            pass

        load_res = self.load_preset(clean_stem)
        if load_res.get("ok"):
            return {"ok": True, "preset_name": clean_stem, "data": load_res.get("data"), "path": target, "delivered_to_main": delivered_to_main}

        return {"ok": delivered_to_main, "preset_name": clean_stem, "path": target}

    def get_author_promo_assets(self) -> dict:
        """读取作者头像与引流二维码图片列表（兼容源码目录、安装目录与 PyInstaller 打包目录）"""
        import base64

        def _find_asset_dir(sub: str = "") -> str:
            candidates = [
                os.path.join(EXE_BASE_DIR, "thefen_assets", sub) if sub else os.path.join(EXE_BASE_DIR, "thefen_assets"),
            ]
            if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
                p_mei = os.path.join(sys._MEIPASS, "thefen_assets", sub) if sub else os.path.join(sys._MEIPASS, "thefen_assets")
                candidates.append(p_mei)
            for c in candidates:
                if os.path.isdir(c):
                    return c
            return ""

        def _find_all_asset_dirs(sub: str = "") -> list:
            candidates = [
                os.path.join(EXE_BASE_DIR, "thefen_assets", sub) if sub else os.path.join(EXE_BASE_DIR, "thefen_assets"),
            ]
            if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
                p_mei = os.path.join(sys._MEIPASS, "thefen_assets", sub) if sub else os.path.join(sys._MEIPASS, "thefen_assets")
                if p_mei not in candidates:
                    candidates.append(p_mei)
            return [c for c in candidates if os.path.isdir(c)]

        def _img_to_b64(img_path: str) -> str:
            if not os.path.isfile(img_path):
                return ""
            ext = os.path.splitext(img_path)[1].lower()
            mime = "image/png" if ext == ".png" else ("image/webp" if ext == ".webp" else "image/jpeg")
            try:
                with open(img_path, "rb") as f:
                    return f"data:{mime};base64,{base64.b64encode(f.read()).decode('ascii')}"
            except Exception:
                return ""

        avatar_b64 = ""
        for av_dir in _find_all_asset_dirs("avatar"):
            av_files = sorted(
                os.listdir(av_dir),
                key=lambda fn: (0 if os.path.splitext(fn)[0].lower() == "author_avatar" else 1, fn.lower()),
            )
            for av_name in av_files:
                if av_name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    av_p = os.path.join(av_dir, av_name)
                    if os.path.isfile(av_p):
                        avatar_b64 = _img_to_b64(av_p)
                        if avatar_b64:
                            break
            if avatar_b64:
                break
        if not avatar_b64:
            for assets_dir in _find_all_asset_dirs():
                for av_name in ("author_avatar.png", "author_avatar.jpg", "author_avatar.jpeg", "author_avatar.webp"):
                    av_p = os.path.join(assets_dir, av_name)
                    if os.path.isfile(av_p):
                        avatar_b64 = _img_to_b64(av_p)
                        if avatar_b64:
                            break
                if avatar_b64:
                    break

        # 文件名到默认展示标题的映射（也可直接将图片命名为中文，如 "公众号：思考有七分.png"）
        label_map = {
            "qr_wechat": "公众号：思考有七分",
            "qr_bilibili": "B站：思考有七分",
            "qr_xiaohongshu": "小红书：思考有七分",
            "qr_coolapk": "酷安：思考有七分",
            "qr_douyin": "抖音：思考有七分",
            "qr_group": "用户交流群",
        }

        qr_order = list(label_map.keys())
        qr_items = []
        seen_names = set()
        # 优先仅以程序目录 thefen_assets/qrcodes 为准（文件夹里有几张就展示几张）；仅当外部目录不存在时回退 _MEIPASS
        qr_dirs = _find_all_asset_dirs("qrcodes")
        for qr_dir in (qr_dirs[:1] if qr_dirs else []):
            files = sorted(
                os.listdir(qr_dir),
                key=lambda fn: (
                    qr_order.index(os.path.splitext(fn)[0]) if os.path.splitext(fn)[0] in qr_order else len(qr_order),
                    fn.lower(),
                ),
            )
            for fn in files:
                low = fn.lower()
                if not low.endswith((".png", ".jpg", ".jpeg", ".webp")):
                    continue
                stem = os.path.splitext(fn)[0]
                if stem in seen_names:
                    continue
                full_p = os.path.join(qr_dir, fn)
                b64 = _img_to_b64(full_p)
                if not b64:
                    continue
                seen_names.add(stem)
                # 若存在同名 .txt 说明文件则优先读取其内容作为介绍文本
                txt_p = os.path.join(qr_dir, f"{stem}.txt")
                if os.path.isfile(txt_p):
                    try:
                        with open(txt_p, "r", encoding="utf-8") as tf:
                            label = tf.read().strip() or stem
                    except Exception:
                        label = label_map.get(stem, stem)
                else:
                    label = label_map.get(stem, stem)
                qr_items.append({"name": stem, "label": label, "img": b64})

        return {
            "authorName": "思考有七分",
            "authorTag": "独立设计与开发",
            "authorBio": "致力于打造克制、通透且具有呼吸感的桌面美学工具。\n所有设计均秉承「思考有七分，留白存三分」的极简哲学。\n欢迎扫描下方二维码关注动态、反馈建议或交流灵感：",
            "avatar": avatar_b64,
            "qrcodes": qr_items,
        }

    def get_bridge_log_tail(self) -> str:
        """读取后台 thefen_media_player_log.log 的内容供前端下拉面板合并展示"""

        if os.path.isfile(LOG_FILE):
            try:
                with open(LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()

                return "".join(lines[-200:])
            except Exception:
                pass

        return ""

    def save_custom_log(self, log_content: str, folder_path: str = "") -> dict:
        try:
            target_dir = resolve_target_save_dir(folder_path)
            out_name = f"thefen_diagnostic_report_{int(time.time())}.txt"
            out_path = os.path.join(target_dir, out_name)

            # 读取用户设置的上限 MB

            max_mb = 5

            try:
                if os.path.exists(CONFIG_FILE):
                    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                        cfg = json.load(f)

                    max_mb = int(cfg.get("settings", {}).get("logMaxMb", 5))
            except Exception:
                pass

            max_chars = max_mb * 1024 * 1024
            full_text = log_content or ""

            if len(full_text.encode("utf-8")) > max_chars:
                # 超出时截取保留最新的内容

                full_text = "…… [已自动修剪超出限制的历史日志] ……\n" + full_text[-max_chars:]

            with open(out_path, "w", encoding="utf-8") as f:
                f.write(full_text)

            return {"ok": True, "path": out_path}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def export_log_file(self, target_dir: str = "") -> dict:
        return self.save_custom_log("", target_dir)

    def restart_smtc(self) -> dict:
        try:
            import bridge
            return bridge.restart_smtc_worker()
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def clear_log_file(self) -> dict:
        try:
            with open(LOG_FILE, "w", encoding="utf-8") as wf:
                wf.write("")

            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

if __name__ == "__main__":
    start_parent_watchdog()
    api = SettingsHostAPI()

    # 读取上次关闭设置窗口时保存的尺寸与位置

    win_w, win_h, win_x, win_y = 1060, 720, None, None

    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)

            b = cfg.get("settings", {}).get("settingsWinBounds")

            if isinstance(b, dict):
                win_w = max(780, int(b.get("w", 1060)))
                win_h = max(480, int(b.get("h", 720)))

                if b.get("x") is not None and b.get("y") is not None:
                    win_x = int(b.get("x"))
                    win_y = int(b.get("y"))
        except Exception:
            pass

    win_x, win_y, win_w, win_h = validate_or_center_window_coords(win_x, win_y, win_w, win_h, 1060, 720)

    # 预先检测保存的主题或系统主题，彻底消除浅色模式打开时从深色闪到浅色的现象

    init_bg = "#18181d"
    theme_param = ""

    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cf = json.load(f)

            st = cf.get("settings", cf).get("settingsTheme", "dark")

            if st == "light":
                init_bg = "#f4f4f7"
                theme_param = ""
            elif st == "system":
                th_info = read_windows_theme_and_accent()

                if not th_info.get("is_dark", True):
                    init_bg = "#f4f4f7"
                    theme_param = ""
    except Exception:
        pass

    start_hidden = ("--start-hidden" in sys.argv)
    sys_theme = read_windows_theme_and_accent()
    acc_hex = sys_theme.get("accentHex", "#52b7e8")
    th_mode = "dark"
    cli_accent = ""
    if "--accent" in sys.argv:
        try:
            ai = sys.argv.index("--accent")
            if ai + 1 < len(sys.argv) and sys.argv[ai + 1].strip():
                cli_accent = sys.argv[ai + 1].strip()
        except Exception:
            pass

    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cf = json.load(f)

            s_dict = cf.get("settings", cf)
            th_mode = s_dict.get("settingsTheme", "dark")

            if s_dict.get("settingsAccentMode") == "custom" and s_dict.get("settingsCustomAccent"):
                acc_hex = s_dict["settingsCustomAccent"]
            elif s_dict.get("settingsAccentMode") == "cover" and cli_accent:
                acc_hex = cli_accent
    except Exception:
        pass

    _html_path = get_resource_path("settings.html")
    try:
        _html_ver = int(os.path.getmtime(_html_path)) if os.path.isfile(_html_path) else int(time.time())
    except Exception:
        _html_ver = 1
    settings_url = _html_path + f"?accent={acc_hex.lstrip('#')}&theme={th_mode}&v={_html_ver}"
    api._is_dark_theme = (init_bg != "#f4f4f7")
    api._initial_show_pending = (not start_hidden)
    api._user_requested_show = (not start_hidden)
    win = webview.create_window(
        title="Aura Prism 设置",
        url=settings_url,
        js_api=api,
        width=win_w,
        height=win_h,
        x=win_x,
        y=win_y,
        min_size=(780, 520),
        hidden=True,
        background_color=init_bg,
        frameless=True,
        easy_drag=False
    )
    api.bind_window(win)
    api._normal_bounds = (win_x, win_y, win_w, win_h)

    _hide_debounce = [0.0]

    def _save_bounds_and_hide():
        """假关闭：立即隐藏窗口并异步保存窗口坐标，保持 WebView2 进程驻留内存实现下次 0 秒瞬开"""
        now_m = time.monotonic()
        if (now_m - _hide_debounce[0]) < 0.08:
            return
        _hide_debounce[0] = now_m

        api._user_requested_show = False
        api._initial_show_pending = False
        api._initial_shown = False

        captured_b = None
        try:
            captured_b = capture_native_window_bounds()
        except Exception:
            pass

        try:
            nf = getattr(win, "native", None)
            def _do_hide_ui():
                if getattr(api, "_user_requested_show", False):
                    return
                try:
                    if nf is not None:
                        nf.Hide()
                except Exception:
                    pass
                try:
                    hwnd = api._get_hwnd() or user32.FindWindowW(None, "Aura Prism 设置")
                    if hwnd:
                        user32.ShowWindow(hwnd, 0)  # SW_HIDE
                except Exception:
                    pass
            if nf is not None and getattr(nf, "InvokeRequired", False) and 'Action' in globals():
                nf.BeginInvoke(Action(_do_hide_ui))
            else:
                _do_hide_ui()
        except Exception:
            pass

        if captured_b:
            def _persist_bounds_bg(b=captured_b):
                try:
                    if os.path.exists(CONFIG_FILE):
                        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                            cfg = json.load(f)
                        if "settings" not in cfg or not isinstance(cfg["settings"], dict):
                            cfg["settings"] = {}
                        cfg["settings"]["settingsWinBounds"] = b
                        with open(CONFIG_FILE, "w", encoding="utf-8") as wf:
                            json.dump(cfg, wf, ensure_ascii=False, indent=2)
                except Exception:
                    pass
            threading.Thread(target=_persist_bounds_bg, daemon=True).start()

    api.bind_close_handler(_save_bounds_and_hide)

    def on_settings_closing():
        _save_bounds_and_hide()
        return False  # 阻止销毁，转为后台隐藏驻留

    win.events.closing += on_settings_closing

    def _harden_settings_webview():
        try:
            nf = getattr(win, "native", None)
            if not nf:
                return
            import clr
            clr.AddReference("System.Windows.Forms")
            import System.Windows.Forms
            def _bind_wv():
                try:
                    for ctrl in nf.Controls:
                        def _attach_core(c_ctrl):
                            core = getattr(c_ctrl, "CoreWebView2", None)
                            if core is None:
                                return False
                            try:
                                core.Settings.IsBuiltInErrorPageEnabled = False
                            except Exception:
                                pass
                            if not getattr(c_ctrl, "_thefen_err_hooked", False):
                                c_ctrl._thefen_err_hooked = True
                                retry_box = {"cnt": 0}
                                def _on_pf(sender, args):
                                    try:
                                        with open(LOG_FILE, "a", encoding="utf-8") as lf:
                                            lf.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [Settings WebView2] ProcessFailed\n")
                                    except Exception:
                                        pass
                                    try:
                                        if retry_box["cnt"] < 4:
                                            retry_box["cnt"] += 1
                                            sender.Reload()
                                    except Exception:
                                        pass
                                def _on_nc(sender, args):
                                    try:
                                        if not args.IsSuccess:
                                            try:
                                                with open(LOG_FILE, "a", encoding="utf-8") as lf:
                                                    lf.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [Settings WebView2] NavigationCompleted failed\n")
                                            except Exception:
                                                pass
                                            if retry_box["cnt"] < 4:
                                                retry_box["cnt"] += 1
                                                sender.Reload()
                                    except Exception:
                                        pass
                                try:
                                    core.ProcessFailed += _on_pf
                                    core.NavigationCompleted += _on_nc
                                except Exception:
                                    pass
                            return True

                        if not _attach_core(ctrl) and not getattr(ctrl, "_thefen_init_hooked", False):
                            ctrl._thefen_init_hooked = True
                            def _on_init_done(sender, args, _c=ctrl):
                                try:
                                    if getattr(args, "IsSuccess", True):
                                        _attach_core(_c)
                                    else:
                                        with open(LOG_FILE, "a", encoding="utf-8") as lf:
                                            lf.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [Settings WebView2] Init failed: {getattr(args, 'InitializationException', '')}\n")
                                except Exception:
                                    pass
                            try:
                                ctrl.CoreWebView2InitializationCompleted += _on_init_done
                            except Exception:
                                pass
                except Exception:
                    pass
            if getattr(nf, "InvokeRequired", False):
                nf.BeginInvoke(System.Windows.Forms.MethodInvoker(_bind_wv))
            else:
                _bind_wv()
        except Exception:
            pass

    def on_settings_before_show():
        try:
            nf = getattr(win, "native", None)
            if nf is not None:
                try:
                    hwnd = api._get_hwnd() or int(nf.Handle.ToInt64())
                    if hwnd and user32.IsWindow(hwnd):
                        dwm = getattr(ctypes.windll, "dwmapi", None)
                        if dwm:
                            dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1 if api._is_dark_theme else 0)), 4)
                            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4)
                except Exception:
                    pass
                if not getattr(nf, "_thefen_closing_hooked", False):
                    nf._thefen_closing_hooked = True
                    def _on_wf_closing(sender, e):
                        try:
                            e.Cancel = True
                        except Exception:
                            pass
                        _save_bounds_and_hide()
                    try:
                        nf.FormClosing += _on_wf_closing
                    except Exception:
                        pass
            _harden_settings_webview()
        except Exception:
            pass

    try:
        win.events.before_show += on_settings_before_show
    except Exception:
        pass

    def on_settings_loaded():
        _harden_settings_webview()
        # 挂载 Windows 11 Win+Z 贴边布局与原生最大化按钮悬浮 Snap Layouts 适配
        try:
            native_form = getattr(win, "native", None)
            if native_form is not None:
                def _setup_snap_layouts():
                    try:
                        if getattr(api, "_snap_layouts_hooked", False):
                            return
                        api._snap_layouts_hooked = True
                        dpi = getattr(native_form, "DeviceDpi", 96) or 96
                        scale = dpi / 96.0
                        btn_w = int(round(34 * scale))
                        btn_h = int(round(52 * scale))
                        close_w = int(round(34 * scale))
                        gap = int(round(3 * scale))
                        pad_r = int(round(9 * scale))

                        # 设置顶层窗口样式并挂载 WM_NCCALCSIZE / WM_GETMINMAXINFO / WM_NCHITTEST 钩子，适配 Win+Z、边缘贴靠排布与动画
                        hwnd = api._get_hwnd() or int(native_form.Handle.ToInt64())
                        if hwnd and user32.IsWindow(hwnd):
                            try:
                                dwm = getattr(ctypes.windll, "dwmapi", None)
                                if dwm:
                                    dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1 if api._is_dark_theme else 0)), 4)
                                    dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(2)), 4)
                            except Exception:
                                pass
                            style = user32.GetWindowLongW(hwnd, -16)
                            # WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_SYSMENU | WS_THICKFRAME | WS_CAPTION -> 开启原生边缘贴靠与最大化缩放动画
                            user32.SetWindowLongW(hwnd, -16, style | 0x00010000 | 0x00020000 | 0x00080000 | 0x00040000 | 0x00C00000)

                            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
                            GWLP_WNDPROC = -4
                            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                            user32.SetWindowLongPtrW.restype = ctypes.c_void_p
                            user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                            user32.CallWindowProcW.restype = ctypes.c_longlong

                            def _top_wndproc(h, msg, wp, lp):
                                if msg == 0x8412:  # WM_SHOW_SETTINGS
                                    try:
                                        api._user_requested_show = True
                                        if api._dom_painted:
                                            api._wake_and_show(activate=True)
                                        else:
                                            api._initial_show_pending = True
                                            threading.Timer(0.6, api.notify_loading_painted).start()
                                    except Exception:
                                        pass
                                    return 0
                                if msg == 0x0083:  # WM_NCCALCSIZE
                                    if wp and user32.IsZoomed(h):
                                        try:
                                            hmon = user32.MonitorFromWindow(h, 2)
                                            if hmon:
                                                mi = MONITORINFOEXW()
                                                mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
                                                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                                                    params = NCCALCSIZE_PARAMS.from_address(lp)
                                                    params.rgrc[0].left = mi.rcWork.left
                                                    params.rgrc[0].top = mi.rcWork.top
                                                    params.rgrc[0].right = mi.rcWork.right
                                                    params.rgrc[0].bottom = mi.rcWork.bottom
                                        except Exception:
                                            pass
                                    return 0
                                elif msg == 0x0024:  # WM_GETMINMAXINFO -> 最大化严格限制在工作区，绝不遮挡任务栏
                                    try:
                                        hmon = user32.MonitorFromWindow(h, 2)
                                        if hmon:
                                            mi = MONITORINFOEXW()
                                            mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
                                            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                                                mmi = MINMAXINFO.from_address(lp)
                                                mmi.ptMaxPosition.x = mi.rcWork.left - mi.rcMonitor.left
                                                mmi.ptMaxPosition.y = mi.rcWork.top - mi.rcMonitor.top
                                                mmi.ptMaxSize.x = mi.rcWork.right - mi.rcWork.left
                                                mmi.ptMaxSize.y = mi.rcWork.bottom - mi.rcWork.top
                                                mmi.ptMaxTrackSize.x = mmi.ptMaxSize.x
                                                mmi.ptMaxTrackSize.y = mmi.ptMaxSize.y
                                        dpi = 96
                                        if hasattr(user32, "GetDpiForWindow"):
                                            dpi = user32.GetDpiForWindow(h) or 96
                                        scale = dpi / 96.0
                                        mmi.ptMinTrackSize.x = int(round(780 * scale))
                                        mmi.ptMinTrackSize.y = int(round(520 * scale))
                                    except Exception:
                                        pass
                                    return 0
                                elif msg == 0x0046 and lp:  # WM_WINDOWPOSCHANGING
                                    try:
                                        wp_struct = ctypes.cast(lp, ctypes.POINTER(WINDOWPOS)).contents
                                        if not (wp_struct.flags & 0x0001):  # not SWP_NOSIZE
                                            is_max = False
                                            if hasattr(user32, "IsZoomed") and user32.IsZoomed(h):
                                                is_max = True
                                            if not is_max:
                                                dpi = 96
                                                if hasattr(user32, "GetDpiForWindow"):
                                                    dpi = user32.GetDpiForWindow(h) or 96
                                                scale = dpi / 96.0
                                                min_w = int(round(780 * scale))
                                                min_h = int(round(520 * scale))
                                                if wp_struct.cx > 0 and wp_struct.cx < min_w:
                                                    wp_struct.cx = min_w
                                                if wp_struct.cy > 0 and wp_struct.cy < min_h:
                                                    wp_struct.cy = min_h
                                    except Exception:
                                        pass
                                elif msg == 0x0232:  # WM_EXITSIZEMOVE
                                    try:
                                        if not (hasattr(user32, "IsZoomed") and user32.IsZoomed(h)):
                                            win_rc = wintypes.RECT()
                                            user32.GetWindowRect(h, ctypes.byref(win_rc))
                                            cur_w = win_rc.right - win_rc.left
                                            cur_h = win_rc.bottom - win_rc.top
                                            dpi = 96
                                            if hasattr(user32, "GetDpiForWindow"):
                                                dpi = user32.GetDpiForWindow(h) or 96
                                            scale = dpi / 96.0
                                            min_w = int(round(780 * scale))
                                            min_h = int(round(520 * scale))
                                            if cur_w < min_w or cur_h < min_h:
                                                new_w = max(cur_w, min_w)
                                                new_h = max(cur_h, min_h)
                                                user32.SetWindowPos(h, 0, win_rc.left, win_rc.top, new_w, new_h, 0x0014)
                                    except Exception:
                                        pass
                                elif msg == 0x033F:  # WM_GETTITLEBARINFOEX
                                    try:
                                        p_info = ctypes.cast(lp, ctypes.POINTER(TITLEBARINFOEX))
                                        if p_info:
                                            win_rc = wintypes.RECT()
                                            user32.GetWindowRect(h, ctypes.byref(win_rc))
                                            cur_dpi = (user32.GetDpiForWindow(h) if hasattr(user32, "GetDpiForWindow") else dpi) or 96
                                            cur_scale = cur_dpi / 96.0
                                            c_btn_w = int(round(34 * cur_scale))
                                            c_btn_h = int(round(52 * cur_scale))
                                            c_close_w = int(round(34 * cur_scale))
                                            c_gap = int(round(3 * cur_scale))
                                            c_pad_r = int(round(9 * cur_scale))
                                            w = win_rc.right - win_rc.left
                                            header_bottom = win_rc.top + c_btn_h
                                            p_info.contents.rcTitleBar.left = win_rc.left
                                            p_info.contents.rcTitleBar.top = win_rc.top
                                            p_info.contents.rcTitleBar.right = win_rc.right
                                            p_info.contents.rcTitleBar.bottom = header_bottom
                                            p_info.contents.rgrect[0] = p_info.contents.rcTitleBar
                                            p_info.contents.rgstate[0] = 0
                                            p_info.contents.rgstate[3] = 0
                                            p_info.contents.rgrect[3].left = win_rc.left + (w - c_pad_r - c_close_w - c_gap - c_btn_w)
                                            p_info.contents.rgrect[3].top = win_rc.top + int(round(9 * cur_scale))
                                            p_info.contents.rgrect[3].right = win_rc.left + (w - c_pad_r - c_close_w - c_gap)
                                            p_info.contents.rgrect[3].bottom = header_bottom
                                            return 1
                                    except Exception:
                                        pass
                                    return 1
                                elif msg == 0x0084:  # WM_NCHITTEST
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
                                elif msg == 0x00A1:  # WM_NCLBUTTONDOWN
                                    if wp == 9:  # HTMAXBUTTON
                                        try:
                                            if user32.IsZoomed(h):
                                                user32.ShowWindow(h, 9)  # SW_RESTORE
                                            else:
                                                user32.ShowWindow(h, 3)  # SW_MAXIMIZE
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
                                        except Exception:
                                            pass
                                        return 0
                                old = getattr(api, "_old_top_wndproc", None)
                                if old:
                                    return user32.CallWindowProcW(old, h, msg, wp, lp)
                                return user32.DefWindowProcW(h, msg, wp, lp)

                            api._top_wndproc_cb = WNDPROC(_top_wndproc)
                            api._old_top_wndproc = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(api._top_wndproc_cb, ctypes.c_void_p))
                            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)

                            if not hasattr(api, "_child_procs"):
                                api._child_procs = {}
                            if not getattr(api, "_child_wndproc_cb", None):
                                def _child_wndproc(ch, cmsg, cwp, clp):
                                    if cmsg == 0x0084:  # WM_NCHITTEST
                                        cx = clp & 0xffff
                                        if cx > 0x7fff: cx -= 0x10000
                                        cy = (clp >> 16) & 0xffff
                                        if cy > 0x7fff: cy -= 0x10000
                                        pt_c = wintypes.POINT(cx, cy)
                                        user32.ScreenToClient(hwnd, ctypes.byref(pt_c))
                                        rc_c = wintypes.RECT()
                                        user32.GetClientRect(hwnd, ctypes.byref(rc_c))
                                        cw_val = rc_c.right - rc_c.left
                                        if (cw_val - pad_r - close_w - gap - btn_w) <= pt_c.x < (cw_val - pad_r - close_w - gap) and 0 <= pt_c.y < btn_h:
                                            return -1  # HTTRANSPARENT -> 转发至顶层窗口响应 HTMAXBUTTON 触发原生贴靠
                                    old_c = getattr(api, "_child_procs", {}).get(ch)
                                    if old_c:
                                        return user32.CallWindowProcW(old_c, ch, cmsg, cwp, clp)
                                    return user32.DefWindowProcW(ch, cmsg, cwp, clp)
                                api._child_wndproc_cb = WNDPROC(_child_wndproc)

                            my_pid = os.getpid()
                            def _subclass_child_windows():
                                try:
                                    def _enum_c(ch, _):
                                        if ch != hwnd and ch not in api._child_procs:
                                            cpid = wintypes.DWORD(0)
                                            user32.GetWindowThreadProcessId(ch, ctypes.byref(cpid))
                                            if cpid.value == my_pid:
                                                old_proc = user32.SetWindowLongPtrW(ch, GWLP_WNDPROC, ctypes.cast(api._child_wndproc_cb, ctypes.c_void_p))
                                                if old_proc:
                                                    api._child_procs[ch] = old_proc
                                        return 1

                                    user32.EnumChildWindows(hwnd, WNDENUMPROC(_enum_c), 0)
                                except Exception:
                                    pass

                            _subclass_child_windows()
                            def _schedule_child_subclass():
                                try:
                                    if getattr(native_form, "InvokeRequired", False) and 'Action' in globals():
                                        native_form.BeginInvoke(Action(_subclass_child_windows))
                                    else:
                                        _subclass_child_windows()
                                except Exception:
                                    pass
                            threading.Timer(0.6, _schedule_child_subclass).start()
                            threading.Timer(1.5, _schedule_child_subclass).start()
                    except Exception:
                        pass

                if getattr(native_form, "InvokeRequired", False) and 'Action' in globals():
                    native_form.Invoke(Action(_setup_snap_layouts))
                else:
                    _setup_snap_layouts()
        except Exception:
            pass

        api._snap_ready = True
        api._mark_ready_prop()

        if api._initial_show_pending and not api._initial_shown:
            if api._dom_painted:
                api.notify_loading_painted()
            else:
                threading.Timer(1.0, api.notify_loading_painted).start()

        if start_hidden and not getattr(api, "_user_requested_show", False):
            try:
                hwnd = api._get_hwnd() or user32.FindWindowW(None, "Aura Prism 设置")
                if hwnd and not getattr(api, "_user_requested_show", False) and not user32.IsWindowVisible(hwnd):
                    user32.ShowWindow(hwnd, 0)
            except Exception:
                pass

        # 挂载底层 WinForms FormClosing 拦截兜底，确保点击右上角 X 100% 触发假关闭隐藏而不销毁
        try:
            native_form = getattr(win, "native", None)

            if native_form is not None and not getattr(native_form, "_thefen_closing_hooked", False):
                native_form._thefen_closing_hooked = True
                def _on_wf_closing(sender, e):
                    try:
                        e.Cancel = True
                    except Exception:
                        pass

                    _save_bounds_and_hide()

                native_form.FormClosing += _on_wf_closing
        except Exception:
            pass
    win.events.loaded += on_settings_loaded

    def _watch_window_visibility():
        was_visible = False

        while True:
            try:
                if _SHOW_EVENT:
                    wait_res = kernel32.WaitForSingleObject(_SHOW_EVENT, 100)
                else:
                    time.sleep(0.1)
                    wait_res = 0x102

                if wait_res == 0:
                    api._user_requested_show = True
                    if api._dom_painted:
                        api._wake_and_show(activate=True)
                        was_visible = True
                        continue
                    elif not api._initial_shown:
                        api._initial_show_pending = True
                        if not getattr(api, "_fallback_timer_started", False):
                            api._fallback_timer_started = True
                            threading.Timer(1.0, api.notify_loading_painted).start()

                hwnd = api._get_hwnd() or user32.FindWindowW(None, "Aura Prism 设置")
                if not hwnd:
                    continue

                is_vis = bool(user32.IsWindowVisible(hwnd))
                if is_vis:
                    api._user_requested_show = True

                if is_vis and not was_visible:
                    # 窗口从隐藏被唤醒显示：恢复 WinForms 与 CoreWebView2Controller 并强制重绘，彻底解决二次打开黑屏
                    api._wake_and_show(activate=True)

                was_visible = is_vis
            except Exception:
                pass

    threading.Thread(target=_watch_window_visibility, daemon=True).start()

    # 移除危险的 os.getppid() 粗暴杀死线程，统一使用已受控守护的 start_parent_watchdog

    win.events.loaded += _harden_settings_webview

    _wv_storage = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism", "wv_settings")
    try:
        os.makedirs(_wv_storage, exist_ok=True)
    except Exception:
        _wv_storage = None
    webview.start(debug=False, storage_path=_wv_storage, private_mode=False)

