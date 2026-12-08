import pathlib
import base64
import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
import time
import webview
try:
    import clr
    clr.AddReference('System')
    clr.AddReference('System.Windows.Forms')
    from System import Action
except Exception:
    Action = None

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
        ("ptReserved", wintypes.POINT),
        ("ptMaxSize", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("ptMinTrackSize", wintypes.POINT),
        ("ptMaxTrackSize", wintypes.POINT),
    ]

class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]

class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [
        ("rgrc", wintypes.RECT * 3),
        ("lppos", ctypes.c_void_p),
    ]

class TITLEBARINFOEX(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcTitleBar", wintypes.RECT),
        ("rgstate", wintypes.DWORD * 6),
        ("rgrect", wintypes.RECT * 6),
    ]

user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]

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

# 兼容迁移：若 AuraPrism 尚无配置但旧 ThefenMediaPlayer 存在配置，自动复制迁移过来

try:
    _legacy_app_data = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "ThefenMediaPlayer")
    _legacy_cfg = os.path.join(_legacy_app_data, "player_config.json")

    if not os.path.exists(CONFIG_FILE) and os.path.exists(_legacy_cfg):
        import shutil
        shutil.copy2(_legacy_cfg, CONFIG_FILE)
except Exception:
    pass

# 为日结视窗分配专属的 WebView2 数据目录，杜绝文件锁冲突

try:
    wv2_dir = os.path.join(APP_DATA_DIR, "webview_data_recap")
    os.makedirs(wv2_dir, exist_ok=True)
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = wv2_dir
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
        "--ignore-gpu-blocklist --enable-gpu-rasterization --enable-oop-rasterization "
        "--enable-accelerated-2d-canvas --enable-zero-copy "
        "--use-angle=d3d11 --disable-gpu-watchdog --disable-background-timer-throttling --disable-backgrounding-occluded-windows --disable-renderer-backgrounding --disable-features=CalculateNativeWinOcclusion,IntensiveWakeupThrottling"
    )
except Exception:
    pass

def get_resource_path(rel_path: str) -> str:
    p_exe = os.path.join(EXE_BASE_DIR, rel_path)

    if os.path.isfile(p_exe):
        return p_exe

    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        p = os.path.join(sys._MEIPASS, rel_path)

        if os.path.isfile(p):
            return p

    p_appdata = os.path.join(APP_DATA_DIR, rel_path)

    if os.path.isfile(p_appdata):
        return p_appdata

    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)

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
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        SYNCHRONIZE = 0x00100000
        h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, parent_pid)

        if not h_proc:
            os._exit(0)

        kernel32.WaitForSingleObject(h_proc, 0xFFFFFFFF)
        kernel32.CloseHandle(h_proc)
        os._exit(0)

    threading.Thread(target=_watch, daemon=True).start()

def get_target_save_folder() -> str:
    try:
        if os.path.isfile(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)

            s = cfg.get("settings", cfg)
            p = (s.get("saveFolderPath") or "").strip()

            if p and os.path.isdir(p):
                return os.path.normpath(p)
    except Exception:
        pass

    pics = os.path.join(os.path.expanduser("~"), "Pictures", "ThefenMediaPlayer")
    os.makedirs(pics, exist_ok=True)
    return pics

class RecapHostAPI:
    def get_logo_svg(self) -> str:
        try:
            p = get_resource_path(os.path.join("others", "logo.svg"))

            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    return f.read()
        except Exception:
            pass

        return ""

    def get_watermark_base64(self) -> str:
        try:
            import urllib.parse
            s = self.get_logo_svg()

            if s:
                return "data:image/svg+xml;charset=utf-8," + urllib.parse.quote(s)
        except Exception:
            pass

        return ""

    def __init__(self):
        self._win = None

    def bind_window(self, win):
        self._win = win

    def get_theme_info(self) -> dict:
        try:
            import bridge
            sys_theme = bridge.read_windows_theme_and_accent()
            settings = {}

            if os.path.isfile(CONFIG_FILE):
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)

                settings = cfg.get("settings", cfg)

            return {
                "system_theme": sys_theme,
                "settings": settings,
                "settingsTheme": settings.get("settingsTheme", "system"),
                "settingsAccentMode": settings.get("settingsAccentMode", "system"),
                "settingsCustomAccent": settings.get("settingsCustomAccent", "#52b7e8")
                        }
        except Exception:
            return {
                "system_theme": {"theme": "dark", "accent_hex": "#52b7e8", "is_light": False},
                "settings": {},
                "settingsTheme": "system",
                "settingsAccentMode": "system",
                "settingsCustomAccent": "#52b7e8"
            }

    def get_history_dates(self) -> list:
        try:
            import bridge
            return bridge.get_history_dates()
        except Exception:
            return [time.strftime("%Y-%m-%d")]

    def get_recap_data(self, platform: str = None, target_date: str = None) -> dict:
        try:
            import bridge
            return bridge.get_today_recap_data(platform, target_date)
        except Exception:
            # 优雅降级：直接从磁盘上的历史 JSON 文件聚合

            today_str = time.strftime("%Y-%m-%d")
            records = []
            seen_ids = set()
            candidate_dirs = [
                os.path.join(APP_DATA_DIR, "history"),
                os.path.join(EXE_BASE_DIR, "history"),
                os.path.join(os.getenv("LOCALAPPDATA", ""), "Programs", "ThefenMediaPlayer", "history")
            ]

            for d in candidate_dirs:
                if not d or not os.path.isdir(d):
                    continue

                h_file = os.path.join(d, f"history_{today_str}.json")

                if os.path.isfile(h_file):
                    try:
                        with open(h_file, "r", encoding="utf-8") as f:
                            for r in json.load(f):
                                rid = r.get("id") or f"{r.get('timestamp')}_{r.get('title')}_{r.get('artist')}"

                                if rid not in seen_ids:
                                    seen_ids.add(rid)
                                    records.append(r)
                    except Exception:
                        pass

            if not records:
                all_files = []

                for d in candidate_dirs:
                    if not d or not os.path.isdir(d): continue

                    for fn in os.listdir(d):
                        if fn.lower().startswith("history_") and fn.lower().endswith(".json"):
                            all_files.append(os.path.join(d, fn))

                if all_files:
                    all_files.sort(reverse=True)

                    try:
                        with open(all_files[0], "r", encoding="utf-8") as f:
                            for r in json.load(f):
                                rid = r.get("id") or f"{r.get('timestamp')}_{r.get('title')}_{r.get('artist')}"

                                if rid not in seen_ids:
                                    seen_ids.add(rid)
                                    records.append(r)
                    except Exception:
                        pass

            for r in records:
                if r.get("platform"):
                    p_name = r["platform"]
                    pl = p_name.lower()

                    if "cloudmusic" in pl or "netease" in pl: r["platform"] = "网易云音乐"
                    elif "qqmusic" in pl: r["platform"] = "QQ音乐"
                    elif "kugou" in pl: r["platform"] = "酷狗音乐"
                    elif "kuwo" in pl: r["platform"] = "酷我音乐"
                    elif "spotify" in pl: r["platform"] = "Spotify"
                    elif "apple" in pl: r["platform"] = "Apple Music"
                    elif "chrome" in pl or "edge" in pl: r["platform"] = "浏览器媒体"

            # 默认锁定媒体支持

            selected_platform = "全部媒体"

            if platform is None or platform == "":
                try:
                    if os.path.isfile(CONFIG_FILE):
                        with open(CONFIG_FILE, "r", encoding="utf-8") as f_cfg:
                            cfg_obj = json.load(f_cfg)

                        loc_app = cfg_obj.get("settings", cfg_obj).get("lockedMediaApp", "")

                        if loc_app:
                            # 简易映射

                            app_l = loc_app.lower()

                            if "cloudmusic" in app_l or "netease" in app_l: selected_platform = "网易云音乐"
                            elif "qqmusic" in app_l: selected_platform = "QQ音乐"
                            elif "kugou" in app_l: selected_platform = "酷狗音乐"
                            elif "kuwo" in app_l: selected_platform = "酷我音乐"
                            elif "spotify" in app_l: selected_platform = "Spotify"
                            elif "apple" in app_l: selected_platform = "Apple Music"
                            elif "chrome" in app_l or "edge" in app_l: selected_platform = "浏览器媒体"
                except Exception:
                    pass
            elif platform not in ("all", "全部", "全部媒体"):
                selected_platform = platform

            if selected_platform and selected_platform not in ("all", "全部", "全部媒体"):
                filter_recs = [r for r in records if r.get("platform") == selected_platform]

            records = filter_recs if filter_recs else records

            if not filter_recs: selected_platform = "全部媒体"
            else:
                selected_platform = "全部媒体"

            song_map = {}

            for r in records:
                k = f"{r.get('title', '')}__{r.get('artist', '')}".lower()
                sec = int(r.get("play_seconds", 30) or 30)

                if k not in song_map:
                    song_map[k] = {**r, "total_seconds": sec, "play_count": 1}
                else:
                    song_map[k]["total_seconds"] += sec
                    song_map[k]["play_count"] += 1

            track_list = sorted(list(song_map.values()), key=lambda x: x["total_seconds"], reverse=True)
            total_sec = sum(x["total_seconds"] for x in track_list)
            dur_m = max(1, total_sec // 60)
            dur_desc = f"{dur_m // 60}小时{dur_m % 60}分钟" if dur_m >= 60 else f"{dur_m}分钟"
            sim_time_dict = {"enabled": False, "hour": 12, "minute": 0}

            if os.path.isfile(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                        cfg = json.load(f)

                    s = cfg.get("settings", cfg)

                    if s.get("debugSimTimeEnabled"):
                        sim_time_dict = {
                            "enabled": True,
                            "hour": int(s.get("debugSimTimeHour", 12)),
                            "minute": int(s.get("debugSimTimeMinute", 0))
                        }
                except Exception:
                    pass

            return {
                "date": today_str,
                "platforms": ["全部媒体"],
                "selected_platform": selected_platform,
                "total_tracks": len(track_list),
                "total_seconds": total_sec,
                "duration_desc": dur_desc,
                "top_artist": track_list[0].get("artist", "音乐漫游者") if track_list else "音乐漫游者",
                "longest_track": track_list[0] if track_list else {"title": "-", "duration_desc": "0分钟"},
                "peak_slot": "今日音乐足迹",
                "tracks": track_list,
                "sim_time": sim_time_dict
            }

    def save_poster(self, data_url: str) -> dict:
        try:
            if "," in data_url:
                _, b64_str = data_url.split(",", 1)
            else:
                b64_str = data_url

            raw_bytes = base64.b64decode(b64_str)
            folder = get_target_save_folder()
            filename = f"ThefenRecap_{time.strftime('%Y%m%d_%H%M%S')}.png"
            full_path = os.path.join(folder, filename)

            with open(full_path, "wb") as f:
                f.write(raw_bytes)

            return {"success": True, "path": full_path, "folder": folder}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def open_save_folder(self):
        try:
            folder = get_target_save_folder()
            os.startfile(folder)
        except Exception:
            pass

    def _get_hwnd(self) -> int:
        if hasattr(self, "_hwnd") and self._hwnd and user32.IsWindow(self._hwnd):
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
        self._hwnd = user32.FindWindowW(None, "Aura Prism - 听歌统计") or user32.FindWindowW(None, "Aura Prism - 今日听歌小结")
        return self._hwnd

    def minimize_window(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd and user32.IsWindow(hwnd):
                user32.ShowWindow(hwnd, 6)
            elif self._win:
                self._win.minimize()
        except Exception:
            pass

    def toggle_maximize_window(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd and user32.IsWindow(hwnd):
                if user32.IsZoomed(hwnd):
                    user32.SendMessageW(hwnd, 0x0112, 0xF120, 0)
                    return False
                else:
                    user32.SendMessageW(hwnd, 0x0112, 0xF030, 0)
                    return True
        except Exception:
            pass
        return False

    def is_maximized(self):
        try:
            hwnd = self._get_hwnd()
            if hwnd and user32.IsWindow(hwnd):
                return bool(user32.IsZoomed(hwnd))
        except Exception:
            pass
        return False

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
            rc = wintypes.RECT()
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
                rc = wintypes.RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    w = rc.right - rc.left
                    h = rc.bottom - rc.top
                    save_window_bounds_registry("RecapWindow", rc.left, rc.top, w, h)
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

                    pt0 = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt0))

                    if is_currently_max:
                        rc_cur = wintypes.RECT()
                        user32.GetWindowRect(hwnd, ctypes.byref(rc_cur))
                        max_w = max(1, rc_cur.right - rc_cur.left)
                        ratio_x = max(0.12, min(0.88, (pt0.x - rc_cur.left) / max_w))

                        win_w, win_h = 600, 780
                        if hasattr(self, "_normal_bounds") and self._normal_bounds:
                            _, _, win_w, win_h = self._normal_bounds
                        win_w = max(500, int(win_w))
                        win_h = max(560, int(win_h))

                        new_left = int(pt0.x - win_w * ratio_x)
                        new_top = int(max(0, pt0.y - 18))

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

                    if native_form is not None:
                        try:
                            from System import Action
                            if getattr(native_form, "InvokeRequired", False):
                                native_form.Invoke(Action(_os_move))
                            else:
                                _os_move()
                        except Exception:
                            _os_move()
                    else:
                        _os_move()

                    rc_end = wintypes.RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc_end)):
                        w = rc_end.right - rc_end.left
                        h = rc_end.bottom - rc_end.top
                        if w >= 500 and h >= 560 and not user32.IsZoomed(hwnd):
                            self._normal_bounds = (rc_end.left, rc_end.top, w, h)
                except Exception:
                    pass

            threading.Thread(target=_do_drag, daemon=True).start()
        except Exception:
            pass

    def show_snap_layouts(self, btn_rect: dict = None):
        """鼠标悬停最大化按钮时调出 Windows 11 原生贴靠布局菜单 (Snap Layouts) 并定位在当前窗口按钮下方"""
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            h_under_cursor = user32.WindowFromPoint(pt)
            GA_ROOT = 2
            root_under = user32.GetAncestor(h_under_cursor, GA_ROOT) if hasattr(user32, "GetAncestor") else None
            if root_under != hwnd and h_under_cursor != hwnd:
                return
            fg_hwnd = user32.GetForegroundWindow()
            if fg_hwnd != hwnd:
                cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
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
            if user32.GetForegroundWindow() != hwnd:
                return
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

                    btn_bottom_screen = 0
                    btn_center_x_screen = 0
                    if isinstance(btn_rect, dict) and "bottom" in btn_rect:
                        cx_px = int(round(float(btn_rect.get("left", 0)) * scale))
                        bottom_px = int(round(float(btn_rect.get("bottom", 0)) * scale))
                        client_pt = wintypes.POINT(cx_px, bottom_px)
                        user32.ClientToScreen(hwnd, ctypes.byref(client_pt))
                        btn_bottom_screen = client_pt.y
                        btn_w = int(round(float(btn_rect.get("width", 34)) * scale))
                        btn_center_x_screen = client_pt.x + (btn_w // 2)

                    start_t = time.time()
                    while time.time() - start_t < 0.8:
                        time.sleep(0.015)
                        win_rc = wintypes.RECT()
                        if not user32.GetWindowRect(hwnd, ctypes.byref(win_rc)):
                            continue

                        if btn_bottom_screen > 0:
                            target_y = btn_bottom_screen + int(round(4 * scale))
                            max_btn_cx = btn_center_x_screen
                        else:
                            header_h = int(round(46 * scale))
                            btn_cx_offset = int(round((8 + 34 + 3 + 17) * scale))
                            target_y = win_rc.top + header_h + int(round(4 * scale))
                            max_btn_cx = win_rc.right - btn_cx_offset

                        def enum_cb(h, lp):
                            if user32.IsWindowVisible(h):
                                buf = ctypes.create_unicode_buffer(256)
                                user32.GetClassNameW(h, buf, 256)
                                cname = buf.value
                                if any(k in cname for k in ("XamlExplorerHostIslandWindow", "SnapFlyout", "Shell_Flyout", "IslandWindow", "Flyout")):
                                    rc = wintypes.RECT()
                                    user32.GetWindowRect(h, ctypes.byref(rc))
                                    fw = rc.right - rc.left
                                    fh = rc.bottom - rc.top
                                    if 120 <= fw <= 900 and 80 <= fh <= 700:
                                        target_x = max_btn_cx - (fw // 2)
                                        hmon = user32.MonitorFromWindow(hwnd, 2)
                                        if hmon:
                                            mi = MONITORINFO()
                                            mi.cbSize = ctypes.sizeof(MONITORINFO)
                                            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                                                target_x = max(mi.rcWork.left + 8, min(mi.rcWork.right - fw - 8, target_x))
                                                if target_y + fh > mi.rcWork.bottom - 8:
                                                    target_y = max(mi.rcWork.top + 8, mi.rcWork.bottom - fh - 8)
                                        if abs(rc.left - target_x) > 4 or abs(rc.top - target_y) > 4:
                                            user32.SetWindowPos(h, 0, int(target_x), int(target_y), 0, 0, 0x0001 | 0x0004 | 0x0010)
                            return True
                        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
                        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
                except Exception:
                    pass

            threading.Thread(target=_reposition_snap, daemon=True).start()
        except Exception:
            pass

    def start_resize(self, dir_name: str):
        """Windows 系统原生 8 向边缘平滑拖拽调整窗口大小"""
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd) or user32.IsZoomed(hwnd):
                return

            dir_norm = str(dir_name).strip().lower()

            def _do_resize():
                try:
                    VK_LBUTTON = 0x01
                    if not (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        return

                    pt0 = wintypes.POINT()
                    if not user32.GetCursorPos(ctypes.byref(pt0)):
                        return

                    rc0 = wintypes.RECT()
                    if not user32.GetWindowRect(hwnd, ctypes.byref(rc0)):
                        return

                    start_x = rc0.left
                    start_y = rc0.top
                    start_w = rc0.right - rc0.left
                    start_h = rc0.bottom - rc0.top

                    min_w, min_h = 500, 560
                    native_form = getattr(self._win, "native", None) if self._win else None

                    cur_w, cur_h = start_w, start_h
                    cur_x, cur_y = start_x, start_y

                    while (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
                        pt = wintypes.POINT()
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
                                user32.SetWindowPos(hwnd, 0, nx, ny, nw, nh, 0x0004 | 0x0010)
                                if native_form is not None:
                                    def _sync_wf():
                                        try:
                                            native_form.SetBounds(nx, ny, nw, nh)
                                        except Exception:
                                            pass
                                    try:
                                        from System import Action
                                        if getattr(native_form, "InvokeRequired", False):
                                            native_form.BeginInvoke(Action(_sync_wf))
                                        else:
                                            _sync_wf()
                                    except Exception:
                                        _sync_wf()

                        time.sleep(0.008)

                    rc_end = wintypes.RECT()
                    if user32.GetWindowRect(hwnd, ctypes.byref(rc_end)):
                        w = rc_end.right - rc_end.left
                        h = rc_end.bottom - rc_end.top
                        if w >= min_w and h >= min_h and not user32.IsZoomed(hwnd):
                            self._normal_bounds = (rc_end.left, rc_end.top, w, h)
                except Exception:
                    pass

            threading.Thread(target=_do_resize, daemon=True).start()
        except Exception:
            pass

    def set_titlebar_theme(self, is_dark: bool):
        try:
            hwnd = self._get_hwnd()
            if not hwnd or not user32.IsWindow(hwnd):
                return
            DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            val = ctypes.c_int(1 if is_dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd,
                DWMWA_USE_IMMERSIVE_DARK_MODE,
                ctypes.byref(val),
                ctypes.sizeof(val)
            )
        except Exception:
            pass

    def close_window(self):
        try:
            if self._win:
                self._win.destroy()
        except Exception:
            pass

def main():
    start_parent_watchdog()
    old_hwnd = user32.FindWindowW(None, "Aura Prism - 听歌统计") or user32.FindWindowW(None, "Aura Prism - 今日听歌小结")

    if old_hwnd:
        user32.SetForegroundWindow(old_hwnd)
        user32.ShowWindow(old_hwnd, 9)
        return

    api = RecapHostAPI()
    html_path = get_resource_path("recap.html")
    s = {}
    cfg_theme = "system"
    cfg_accent_mode = "system"
    cfg_custom_accent = "#52b7e8"

    try:
        if os.path.isfile(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                c = json.load(f)

            s = c.get("settings", c)
            cfg_theme = s.get("settingsTheme", "system")
            cfg_accent_mode = s.get("settingsAccentMode", "system")
            cfg_custom_accent = s.get("settingsCustomAccent", "#52b7e8")
    except Exception:
        pass

    try:
        import bridge
        sys_theme = bridge.read_windows_theme_and_accent()
    except Exception:
        sys_theme = {"isDark": True, "is_dark": True, "accentHex": "#52b7e8"}

    sys_is_dark = sys_theme.get("isDark", sys_theme.get("is_dark", True))

    if cfg_theme == "light":
        init_is_dark = False
    elif cfg_theme == "dark":
        init_is_dark = True
    else:
        init_is_dark = bool(sys_is_dark)

    if cfg_accent_mode == "custom" and cfg_custom_accent:
        init_accent = cfg_custom_accent
    elif cfg_accent_mode == "cover":
        init_accent = s.get("lastCoverAccentHex") or sys_theme.get("accentHex") or sys_theme.get("accent_hex") or "#52b7e8"
    else:
        init_accent = sys_theme.get("accentHex") or sys_theme.get("accent_hex") or "#52b7e8"

    bg_hex = "#18181d" if init_is_dark else "#f4f4f7"
    theme_str = "dark" if init_is_dark else "light"
    clean_acc = init_accent.lstrip("#")

    # 使用本地干净路径，杜绝 WebView2 报 ERR_FILE_NOT_FOUND

    win = webview.create_window(
        title="Aura Prism - 听歌统计",
        url=pathlib.Path(html_path).resolve().as_uri() if os.path.exists(html_path) else html_path,
        js_api=api,
        width=600,
        height=780,
        resizable=True,
        min_size=(500, 560),
        frameless=True,
        easy_drag=False,
        on_top=False,
        background_color=bg_hex
    )
    api.bind_window(win)

    def on_loaded():
        api.set_titlebar_theme(init_is_dark)

        # 挂载 Windows 11 Win+Z 贴边布局与原生最大化按钮悬浮 Snap Layouts 适配
        try:
            native_form = getattr(win, "native", None)
            if native_form is not None:
                def _setup_snap_layouts():
                    try:
                        dpi = getattr(native_form, "DeviceDpi", 96) or 96
                        scale = dpi / 96.0
                        btn_w = int(round(34 * scale))
                        btn_h = int(round(52 * scale))
                        close_w = int(round(34 * scale))
                        gap = int(round(3 * scale))
                        pad_r = int(round(9 * scale))

                        hwnd = api._get_hwnd() or int(native_form.Handle.ToInt64())
                        if hwnd and user32.IsWindow(hwnd):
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
                                if msg == 0x0083:  # WM_NCCALCSIZE
                                    if wp and user32.IsZoomed(h):
                                        try:
                                            hmon = user32.MonitorFromWindow(h, 2)
                                            if hmon:
                                                mi = MONITORINFO()
                                                mi.cbSize = ctypes.sizeof(MONITORINFO)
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
                                            mi = MONITORINFO()
                                            mi.cbSize = ctypes.sizeof(MONITORINFO)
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
                                        mmi.ptMinTrackSize.x = int(round(500 * scale))
                                        mmi.ptMinTrackSize.y = int(round(560 * scale))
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
                                                min_w = int(round(500 * scale))
                                                min_h = int(round(560 * scale))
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
                                            min_w = int(round(500 * scale))
                                            min_h = int(round(560 * scale))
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
                                            w = win_rc.right - win_rc.left
                                            header_bottom = win_rc.top + btn_h
                                            p_info.contents.rcTitleBar.left = win_rc.left
                                            p_info.contents.rcTitleBar.top = win_rc.top
                                            p_info.contents.rcTitleBar.right = win_rc.right
                                            p_info.contents.rcTitleBar.bottom = header_bottom
                                            p_info.contents.rgrect[0] = p_info.contents.rcTitleBar
                                            p_info.contents.rgstate[0] = 0
                                            p_info.contents.rgstate[3] = 0
                                            p_info.contents.rgrect[3].left = win_rc.left + (w - pad_r - close_w - gap - btn_w)
                                            p_info.contents.rgrect[3].top = win_rc.top + int(round(9 * scale))
                                            p_info.contents.rgrect[3].right = win_rc.left + (w - pad_r - close_w - gap)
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
                                    # 原生边缘拖拽尺寸调整支持
                                    if not user32.IsZoomed(h):
                                        border = int(round(8 * scale))
                                        if pt.x < border and pt.y < border:
                                            return 13
                                        if pt.x >= w - border and pt.y < border:
                                            return 14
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
                                old = getattr(api, "_old_top_wndproc", None)
                                if old:
                                    return user32.CallWindowProcW(old, h, msg, wp, lp)
                                return user32.DefWindowProcW(h, msg, wp, lp)

                            api._top_wndproc_cb = WNDPROC(_top_wndproc)
                            api._old_top_wndproc = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(api._top_wndproc_cb, ctypes.c_void_p))
                            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
                    except Exception:
                        pass

                try:
                    from System import Action
                    if getattr(native_form, "InvokeRequired", False):
                        native_form.Invoke(Action(_setup_snap_layouts))
                    else:
                        _setup_snap_layouts()
                except Exception:
                    _setup_snap_layouts()
        except Exception:
            pass

        try:
            win.evaluate_js(f"window.__thefen_apply_theme && window.__thefen_apply_theme('{theme_str}', '{clean_acc}');")
        except Exception:
            pass

    def _harden_recap_webview():
        try:
            nf = getattr(win, "native", None)
            if not nf:
                return
            import clr
            clr.AddReference("System.Windows.Forms")
            import System.Windows.Forms
            target_uri = pathlib.Path(html_path).resolve().as_uri() if os.path.exists(html_path) else html_path
            def _bind_wv():
                try:
                    for ctrl in nf.Controls:
                        core = getattr(ctrl, "CoreWebView2", None)
                        if core is not None:
                            try:
                                core.Settings.IsBuiltInErrorPageEnabled = False
                            except Exception:
                                pass
                            if not getattr(ctrl, "_thefen_err_hooked", False):
                                ctrl._thefen_err_hooked = True
                                retry_box = {"cnt": 0}
                                def _on_pf(sender, args):
                                    try:
                                        if retry_box["cnt"] < 4:
                                            retry_box["cnt"] += 1
                                            sender.Reload()
                                    except Exception:
                                        pass
                                def _on_nc(sender, args):
                                    try:
                                        if not args.IsSuccess and retry_box["cnt"] < 4:
                                            retry_box["cnt"] += 1
                                            sender.Reload()
                                    except Exception:
                                        pass
                                try:
                                    core.ProcessFailed += _on_pf
                                    core.NavigationCompleted += _on_nc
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

    win.events.loaded += on_loaded
    win.events.loaded += _harden_recap_webview

    def on_moved(x, y):
        try:
            win.evaluate_js("window.closeMediaDropdown && window.closeMediaDropdown(); window.closeCalendarPopup && window.closeCalendarPopup();")
        except Exception:
            pass

    try:
        win.events.moved += on_moved
    except Exception:
        pass

    _wv_storage = os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AuraPrism", "wv_recap")
    try:
        os.makedirs(_wv_storage, exist_ok=True)
    except Exception:
        _wv_storage = None
    webview.start(debug=False, storage_path=_wv_storage, private_mode=False)

if __name__ == "__main__":
    main()

