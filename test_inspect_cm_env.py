import ctypes, time, os, glob
from ctypes import wintypes

user32 = ctypes.windll.user32

def enum_windows():
    results = []
    def _cb(hwnd, extra):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                results.append((hwnd, pid.value, title))
        return True
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return results

print("=== NetEase Windows ===")
for hwnd, pid, title in enum_windows():
    if "cloudmusic" in title.lower() or "网易云" in title:
        print(f"HWND: {hwnd}, PID: {pid}, Title: {title}")

# Check local files of NetEase
local_app = os.getenv("LOCALAPPDATA")
netease_dir = os.path.join(local_app, "Netease")
if os.path.exists(netease_dir):
    print("=== NetEase LocalAppData files ===")
    for root, dirs, files in os.walk(netease_dir):
        for f in files:
            if "log" in f.lower() or "history" in f.lower() or "storage" in f.lower():
                fp = os.path.join(root, f)
                try:
                    mtime = os.path.getmtime(fp)
                    if time.time() - mtime < 300: # modified in last 5 mins
                        print(f"Recently modified: {fp} (size: {os.path.getsize(fp)})")
                except Exception:
                    pass
