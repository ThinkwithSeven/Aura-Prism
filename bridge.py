def sync_live_child_settings_state():
    # 严格尊重持久化配置中的用户开关状态，绝不根据残留句柄强行覆盖为 True
    pass

import asyncio
import base64
import ctypes
from ctypes import wintypes
import hashlib
import http.client
import json
import os
import re
import socket
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import winreg
_CACHED_SYSTEM_FONTS = None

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

def get_installed_system_fonts() -> list:
    """从 Windows 注册表高速读取系统及用户已安装的全部字体名称"""
    global _CACHED_SYSTEM_FONTS

    if _CACHED_SYSTEM_FONTS is not None:
        return _CACHED_SYSTEM_FONTS

    fonts = set()
    reg_targets = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),

    ]

    for root, subkey in reg_targets:
        try:
            with winreg.OpenKey(root, subkey) as k:
                i = 0

                while True:
                    try:
                        name, _, _ = winreg.EnumValue(k, i)
                        clean = re.sub(r"\s*\((TrueType|OpenType)\)$", "", name, flags=re.IGNORECASE).strip()

                        for fn in clean.split("&"):
                            fn = fn.strip()

                            if fn and not fn.startswith("@"):
                                fonts.add(fn)

                        i += 1

                    except OSError:
                        break

        except Exception:
            pass

    for d in ["Microsoft YaHei", "Segoe UI", "PingFang SC", "HarmonyOS Sans SC", "SimSun", "SimHei", "KaiTi", "Arial"]:
        fonts.add(d)

    def _font_sort_key(name):
        has_chinese = any('\u4e00' <= ch <= '\u9fff' for ch in name)

        return (0 if has_chinese else 1, name.lower())

    _CACHED_SYSTEM_FONTS = sorted(list(fonts), key=_font_sort_key)

    return _CACHED_SYSTEM_FONTS

PORT = 38765
SONG_CACHE = {}
FETCHING_KEYS = set()
CURRENT_FETCH_TOKEN = 0
CONNECTED_CLIENTS = set()
RESTART_COUNT = 0
ACTIVE_PS_PROC = None
BRIDGE_EVENT_LOOP = None
HOST_CMD_HANDLER = None

def get_exe_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)

    return os.path.dirname(os.path.abspath(__file__))

EXE_BASE_DIR = get_exe_dir()
LOG_FILE = os.path.join(EXE_BASE_DIR, "thefen_media_player_log.log")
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

FACTORY_DEFAULT_SETTINGS = {
    "ambientFilterEnabled": True,
    "ambientFilterIntensity": 100,
    "ambientFilterIntensityDawn": 100,
    "ambientFilterIntensityNoon": 100,
    "ambientFilterIntensityDusk": 100,
    "ambientFilterIntensityNight": 100,
    "audioDeviceLockFeatureEnabled": True,
    "audioDeviceLocked": False,
    "lockedAudioDeviceId": "",
    "selectedAudioDeviceId": "",
    "selectedMediaApp": "",
    "mediaSessionLockFeatureEnabled": True,
    "mediaSessionLocked": False,
    "lockedSessionId": "",
    "mediaSessionLockEnabled": True,
    "tbCoverSmartInvert": True,
    "debugSimTimeEnabled": False,
    "debugSimTimeHour": 12,
    "debugSimTimeMinute": 0,
    "advancedModeEnabled": False,
    "coverLeftGap": 80,
    "coverLyricGap": 32,
    "coverAdaptiveSize": True,
    "playerScaleAdaptive": True,
    "settingsScaleAdaptive": True,
    "recapScaleAdaptive": True,
    "recapScalePct": 100,
    "progressStyle": "fluid_cloud",
    "bgBeatPulseEnabled": True,
    "bgBeatPulseIntensity": 100,
    "bgBeatPulseSensitivity": 100,
    "coverStrokeGradientEnabled": True,
    "metaSwitchAnimEnabled": True,
    "preludeCountdownEnabled": True,
    "preludeMinThresholdSec": 1,
    "preludeOnlyShowWhenWaiting": True,
    "interludeCountdownEnabled": True,
    "interludeOnlyShowWhenWaiting": True,
    "interludeMinThresholdSec": 8,
    "interludeShowSecondsText": True,
    "capsuleEnabled": False,
    "capsuleBgMode": "cover_blur",
    "capsuleBgBlur": 30,
    "capsuleBgBrightness": 75,
    "capsuleCoverBlur": 28,
    "capsuleCoverBrightness": 75,
    "capsuleShowLyric": True,
    "capsuleShowTime": False,
    "capsuleLockPos": False,
    "lockedMediaApp": "",
    "capsuleCustomColor": "#1c1c24",
    "capsuleCoverSize": 52,
    "capsuleCoverQuality": 90,
    "capsuleWidth": 320,
    "capsuleDisplayMode": "hover_switch",
    "capsuleShowBtnPrev": True,
    "capsuleShowBtnToggle": True,
    "capsuleShowBtnNext": True,
    "capsuleShowBtnRepeat": True,
    "capsuleShowBtnLock": True,
    "capsuleLocked": False,
    "capsuleShowControlsWhenLocked": False,
    "capsuleShowUnlockBtnWhenLocked": True,
    "capsuleShowCloseBtnWhenLocked": True,
    "capsuleShowLockWhenLocked": True,
    "menuShowMediaList": True,
    "menuShowAudioDevices": True,
    "capsuleFontFamily": "",
    "capsuleCtrlGap": 6,
    "capsuleCtrlSize": 28,
    "capsuleCtrlBgShape": "circle",
    "capsuleTitleSize": 14,
    "capsuleArtistSize": 12,
    "capsuleTitleWeight": 700,
    "capsuleArtistWeight": 500,
    "capsuleTitleLs": 0,
    "capsuleArtistLs": 0,
    "capsuleTitleMarqueeEnabled": True,
    "capsuleTitleSpeed": 24,
    "capsuleArtistMarqueeEnabled": True,
    "capsuleArtistSpeed": 24,
    "capsuleMetaGap": 4,
    "volumeTopGap": 12,
    "capsuleMarqueeEnabled": True,
    "capsuleMarqueeSpeed": 24,
    "capsuleFancyCutoff": True,
    "wsPort": 38765,
    "settingsTheme": "dark",
    "filterPseudoInstrumentalLyrics": True,
    "settingsAccentMode": "system",
    "settingsCustomAccent": "#52b7e8",
    "settingsScalePct": 100,
    "playerScalePct": 100,
    "gpuAccelEnabled": True,
    "gpuDevice": "default",
    "bgEffectType": "fluid",
    "bgRenderFps": 30,
    "bgQuality": 100,
    "fluidSpeed": 15,
    "bgBrightness": 85,
    "bgBlur": 75,
    "bgSaturate": 175,
    "bgContrast": 120,
    "bgHue": 0,
    "noLyricsCenter": False,
    "lyricLowPerfMode": False,
    "lyricSingleLineScroll": False,
    "lyricLockActiveWidth": False,
    "lyricWrapAnimEnabled": True,
    "lyricSize": 48,
    "transSize": 36,
    "lyricWeight": 700,
    "lyricLetterSpacing": 0.5,
    "transLetterSpacing": 0,
    "lyricLineGap": 16,
    "lyricTransGap": 8,
    "activeLyricScale": 140,
    "lyricRightGap": 50,
    "lyricOffsetY": 0,
    "upcomingCount": 6,
    "lyricOffsetControl": 0,
    "wordSweepSpeed": 80,
    "lineSwitchSpeed": 80,
    "lineSpringBounce": 80,
    "glowBrightness": 130,
    "glowDist": 250,
    "lyricBlurFutureEnabled": True,
    "lyricBlurFutureLevel": 10,
    "lyricBlurStepEnabled": True,
    "lyricBlurStepLevel": 31,
    "lyricBlurPastEnabled": True,
    "lyricBlurPastLevel": 18,
    "lyricOpacityFuture": 75,
    "lyricOpacityActiveUnsung": 50,
    "lyricOpacityActiveSung": 100,
    "lyricOpacityPast": 50,
    "coverSize": 520,
    "coverScalePct": 100,
    "coverRadius": 40,
    "savedCoverRadius": 40,
    "coverRotateEnabled": False,
    "coverRotateSpeed": 20,
    "coverAnimEnabled": True,
    "coverAnimType": "push",
    "coverAnimIntensity": 100,
    "coverStrokeEnabled": True,
    "coverStrokeWidth": 6,
    "coverStrokeColorMode": "theme",
    "coverStrokeCustomColor": "#60cdff",
    "coverGlowEnabled": True,
    "coverGlowColorSource": "theme",
    "coverGlowIntensity": 100,
    "titleSize": 42,
    "artistSize": 22,
    "titleLs": 0,
    "artistLs": 0,
    "titleArtistGap": 8,
    "metaWeight": 700,
    "metaOpacity": 100,
    "metaFancyCutoff": True,
    "titleMarqueeEnabled": True,
    "titleMarqueeSpeed": 24,
    "artistMarqueeEnabled": True,
    "artistMarqueeSpeed": 24,
    "topBtnSizePct": 140,
    "topBtnGap": 16,
    "topBtnResidentBg": False,
    "ctrlAnimEnabled": True,
    "ctrlBgShape": "circle",
    "playBtnResidentBg": True,
    "navBtnResidentBg": False,
    "lyricBtnResidentBg": False,
    "repeatBtnResidentBg": False,
    "leftAuxBtnAction": "lyric",
    "rightAuxBtnAction": "order",
    "ctrlScalePct": 135,
    "playBtnFollowScale": True,
    "playBtnScalePct": 195,
    "pauseBtnSeparateSize": False,
    "pauseBtnSize": 48,
    "ctrlOpacityPct": 100,
    "metaCtrlGap": 20,
    "ctrlHoverGlowPct": 100,
    "progressHeight": 13,
    "timeFontSize": 20,
    "timeFontWeight": 700,
    "playerTimeFontSize": 20,
    "playerTimeFontWeight": 700,
    "lyricAnimSpeed": 100,
    "fancyTimeDisplay": True,
    "progressHoverGlow": True,
    "progressGlowPct": 100,
    "volumeBarEnabled": True,
    "volumeHeight": 13,
    "volumeTopGap": 12,
    "volumeIconSize": 18,
    "volumeOpacityPct": 100,
    "volumeIconOpacityPct": 100,
    "progressOpacityPct": 100,
    "timeOpacityPct": 100,
    "ctrlOpacityPct": 100,
    "titleOpacityPct": 100,
    "artistOpacityPct": 100,
    "topBtnOpacityPct": 100,
    "virtualTimelineEnabled": True,
    "playOrderMode": "repeat-all",
    "dtEnabled": False,
    "dtLocked": False,
    "dtShowLockWhenLocked": True,
    "dtCenterLockX": False,
    "dtSmartInvert": True,
    "dtShowBg": True,
    "dtBgOpacity": 50,
    "dtBgBlur": 20,
    "dtHoverFadeEnabled": False,
    "dtHoverLyricTrans": 50,
    "dtScalePct": 100,
    "dtLineMode": "double",
    "dtSecondLineContent": "trans",
    "dtFontSize": 30,
    "dtSecFontSize": 20,
    "dtFontWeight": 700,
    "dtLineGap": 10,
    "dtColorMode": "white",
    "dtCustomColor": "#60cdff",
    "dtSwitchEffect": "ud",
    "dtAnimSpeed": 100,
    "dtAnimAmplitude": 100,
    "dtGlowSize": 100,
    "dtFancyCutoff": True,
    "dtShowControls": True,
    "dtControlsCount": "all",
    "dtCtrlBgShape": "circle",
    "dtCtrlScalePct": 90,
    "dtCtrlGlowPct": 50,
    "dtCtrlGap": 14,
    "dtTopMargin": 8,
    "dtCtrlLyricGap": 10,
    "dtBottomMargin": 10,
    "tbEnabled": False,
    "tbMonitorId": "PRIMARY",
    "tbPos": "right",
    "tbWidthMode": "dynamic",
    "tbDynamicWidth": True,
    "tbMaxWidth": 440,
    "tbLeftMargin": 16,
    "tbRightMargin": 16,
    "tbLineMode": "double",
    "tbInlineTrans": False,
    "tbInlineOverflowMode": "split",
    "tbShowCover": False,
    "tbCoverSize": 26,
    "tbCoverQuality": 100,
    "tbMetaOverflowMode": "split",
    "tbMetaGap": 4,
    "tbMetaGlowSize": 60,
    "tbMetaFancySwitch": True,
    "tbMetaSwitchDir": "ud",
    "tbCtrlSize": 26,
    "tbSpecMode": "stereo",
    "tbSpecAnchor": "center",
    "tbSpecSensitivity": 150,
    "tbSpecSmooth": True,
    "tbShowMeta": False,
    "tbShowArtist": True,
    "tbMetaMultiline": True,
    "tbMetaMaxWidth": 125,
    "tbTitleSize": 13,
    "tbArtistSize": 11,
    "tbTitleWeight": 700,
    "tbArtistWeight": 500,
    "tbMetaWeight": 600,
    "tbTitleMarqueeEnabled": True,
    "tbTitleMarqueeSpeed": 24,
    "tbArtistMarqueeEnabled": True,
    "tbArtistMarqueeSpeed": 24,
    "tbMetaMarqueeEnabled": True,
    "tbMetaMarqueeSpeed": 24,
    "tbMetaFancyCutoff": True,
    "tbShowControls": False,
    "tbShowBtnPrev": True,
    "tbShowBtnToggle": True,
    "tbShowBtnNext": True,
    "tbShowBtnRepeat": True,
    "tbCtrlBgShape": "circle",
    "tbShowVisualizer": False,
    "tbSpecCount": 16,
    "tbSpecWidth": 3,
    "tbSpecGap": 2,
    "tbSpecRadius": True,
    "tbSpecColorMode": "theme",
    "tbFontSize": 16,
    "tbSecFontSize": 12,
    "tbFontWeight": 600,
    "tbLineGap": 2,
    "tbColorMode": "white",
    "tbCustomColor": "#60cdff",
    "tbSwitchDir": "ud",
    "tbFancySwitch": True,
    "tbAnimSpeed": 100,
    "tbSpringBounce": 30,
    "tbFancyCutoff": True,
    "tbGlowSize": 80,
    "coverMetaGap": 24,
    "tbCtrlBgPad": 0,
    "vsyncEnabled": True,
    "maxFpsLimit": 60,
    "debugFpsLimitEnabled": False,
    "debugFpsLimitMax": 60,
    "debugShowHud": False,
    "debugShowWireframe": False,
    "debugSimCenterEnabled": False,
    "debugSimCenterWidth": 0,
    "autoStartOnBoot": False,
    "transOverflowWrap": True,
    "transFancyWrap": True,
    "dtPosX": -99999,
    "dtPosY": -99999,
    "lyricDisplayMode": "scale_wrap",
    "tbCoverStrokeEnabled": False,
    "tbCoverStrokeWidth": 2,
    "tbCoverStrokeColorMode": "theme",
    "tbCtrlGap": 3,
    "playerFontFamily": "",
    "dtFontFamily": "",
    "tbFontFamily": "",
    "saveFolderPath": "",
    "titleWeight": 700,
    "titleLs": 0,
    "artistWeight": 500,
    "artistLs": 0,
    "dtFontWeight": 700,
    "dtLetterSpacing": 0.5,
    "transWeight": 600,
    "coverQuality": 100,
    "titleMarqueeSpeed": 24,
    "artistMarqueeSpeed": 24,
    "timeFontSize": 20,
    "timeFontWeight": 700,
    "playBtnFollowScale": True,
    "playBtnScalePct": 150,
    "dtShowBtnRepeat": True,
    "dtShowBtnLock": True,
    "dtSecFontWeight": 500,
    "dtSecLetterSpacing": 0,
    "lyricOffsetMs": 0,
    "logMaxMb": 5,
    "recapExportSignature": "AURA PRISM",
    "showMediaCapsNotification": True,
    "capsuleEnabled": False,
    "capsuleLocked": False,
    "capsuleShowLockWhenLocked": True,
    "capsuleShowBtnLock": True,
    "capsuleAlwaysOnTop": True,

    # 播放页
    "bgCustomColor": "#141418",
    "closeWindowAction": "minimize",
    "coverOffsetX": 0,
    "coverOffsetY": 0,
    "lyricOffsetX": 0,
    "lyricWrapBounce": 30,
    "lyricWrapSpeed": 80,
    "wordSweepRate": 100,
    "playerWinBounds": None,
    "settingsWinBounds": None,
    "windowRect": None,

    # 桌面歌词
    "dtShowTranslation": True,
    "dtTwoLineLyricAnim": True,
    "dtLyricSwitchSpeed": 80,
    "dtLyricSpringBounce": 40,
    "dtShowBtnToggle": True,
    "dtShowBtnPrev": True,
    "dtShowBtnNext": True,

    # 任务栏歌词
    "tbShowLyrics": True,
    "tbTwoLineLyricAnim": True,
    "tbSecondLineContent": "trans",
    "tbSecInlineTrans": True,
    "tbInlineTransFontSize": 12,
    "tbInlineTransFontWeight": 500,
    "tbInlineTransLetterSpacing": 0,
    "tbSecInlineTransFontSize": 12,
    "tbSecInlineTransFontWeight": 500,
    "tbSecInlineTransLetterSpacing": 0,
    "tbCoverStrokeCustomColor": "#60cdff",
    "tbLetterSpacing": 0.5,
    "tbSecLetterSpacing": 0,
    "tbTitleLs": 0,
    "tbArtistLs": 0,
    "tbLyricSwitchSpeed": 80,
    "tbLyricSpringBounce": 40,
    "tbSecFontWeight": 500,
    "tbSpecAutoInvert": True,
    "tbModulesOrder": ["cover", "meta", "controls", "visualizer", "lyrics"],

    # 胶囊控件
    "capsuleControlsSize": 26,
    "capsuleHeight": 36,
    "capsuleRadius": 18,
    "capsuleSmartInvert": True

}

def sanitize_lyric_offset(val) -> int:
    try:
        v = int(round(float(val or 0)))

        return int(round(v / 20.0) * 20)

    except Exception:
        return 0

def _load_factory_default_preset_settings():
    for candidate_dir in [
        os.path.join(EXE_BASE_DIR, "thefen_default_presets"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "thefen_default_presets"),
        r"c:\Users\Thecuqf\Desktop"

    ]:
        p = os.path.join(candidate_dir, "通用默认设置.json")

        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)

                s = data.get("settings", data)

                if isinstance(s, dict) and len(s) > 50:
                    FACTORY_DEFAULT_SETTINGS.update(s)
                    break

            except Exception:
                pass

_load_factory_default_preset_settings()
HISTORY_DIR = os.path.join(APP_DATA_DIR, "history")
os.makedirs(HISTORY_DIR, exist_ok=True)

class DailyListeningTracker:
    def __init__(self):
        self.current_key = ""
        self.play_seconds = 0.0
        self.last_tick = 0.0
        self.last_pos_ms = 0
        self.recorded = False
        self.current_record_id = ""
        self.start_time_str = ""
        self.last_save_sec = 0.0
        self.current_meta = {}

    def on_tick(self, state: dict):
        now = time.time()

        if not state or not state.get("active") or not state.get("is_playing"):
            if self.recorded and (self.play_seconds - self.last_save_sec >= 1.5):
                self.save_or_update_record()

            self.last_tick = now
            return

        title = str(state.get("title", "")).strip()
        artist = str(state.get("artist", "")).strip()

        if not title:
            self.last_tick = now
            return

        key = f"{title}_{artist}"
        pos_ms = int(state.get("position_ms", 0) or 0)
        dur_ms = int(state.get("duration_ms", 0) or 0)
        cov = state.get("cover") or state.get("smtc_cover") or ""
        plat = state.get("app", "系统媒体")
        album = state.get("album", "")

        # 检测切歌或单曲循环重头播放（进度条大幅回退且之前已有效播放超过 20 秒）
        is_replay_loop = (
            key == self.current_key
            and self.recorded
            and self.play_seconds >= 20.0
            and self.last_pos_ms > 25000
            and pos_ms < 8000

        )

        if key != self.current_key or is_replay_loop:
            if self.recorded and self.current_record_id:
                self.save_or_update_record()

            self.current_key = key
            self.play_seconds = 0.0
            self.last_tick = now
            self.last_pos_ms = pos_ms
            self.recorded = False
            self.current_record_id = f"{int(now * 1000)}"
            self.start_time_str = time.strftime("%H:%M")
            self.last_save_sec = 0.0
            self.current_meta = {
                "title": title,
                "artist": artist,
                "album": album,
                "platform": plat,
                "cover": cov

            }
            return

        self.last_pos_ms = max(self.last_pos_ms, pos_ms) if pos_ms >= self.last_pos_ms - 3000 else pos_ms

        # 持续更新封面与平台信息（解决前 15 秒云端高清封面尚未返回导致无封面的问题）

        if cov and not self.current_meta.get("cover"):
            self.current_meta["cover"] = cov

            if self.recorded:
                self.save_or_update_record()

        if album and not self.current_meta.get("album"):
            self.current_meta["album"] = album

        if plat and plat != "系统媒体":
            self.current_meta["platform"] = plat

        dt = now - self.last_tick
        self.last_tick = now

        if 0 < dt < 3.0:
            self.play_seconds += dt

        if not self.recorded:
            is_valid = (self.play_seconds >= 12.0) or (dur_ms > 0 and pos_ms >= 0.4 * dur_ms and self.play_seconds >= 5.0)

            if is_valid:
                self.recorded = True
                self.save_or_update_record(is_first=True)

        else:
            # 已记录曲目：每继续收听满 5 秒实时持久化更新时长与结束时间，绝不丢失收听时长

            if self.play_seconds - self.last_save_sec >= 5.0:
                self.save_or_update_record(is_first=False)

    def save_or_update_record(self, is_first: bool = False):
        try:
            self.last_save_sec = self.play_seconds
            today_str = time.strftime("%Y-%m-%d")
            filepath = os.path.join(HISTORY_DIR, f"history_{today_str}.json")
            bak_path = filepath + ".bak"
            tmp_path = filepath + ".tmp"
            history = []

            if os.path.isfile(filepath):
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, list):
                        history = loaded
                except Exception as load_err:
                    log_bridge(f"主历史文件加载异常 ({today_str}): {load_err}")
                    if os.path.isfile(bak_path):
                        try:
                            with open(bak_path, "r", encoding="utf-8") as bf:
                                loaded_bak = json.load(bf)
                            if isinstance(loaded_bak, list):
                                history = loaded_bak
                                log_bridge(f"已成功从备份恢复历史足迹 ({today_str})")
                        except Exception:
                            pass

            if not history:
                mirror_fp = os.path.join(EXE_BASE_DIR, "history", f"history_{today_str}.json")
                if os.path.isfile(mirror_fp):
                    try:
                        with open(mirror_fp, "r", encoding="utf-8") as mf:
                            loaded_m = json.load(mf)
                        if isinstance(loaded_m, list):
                            history = loaded_m
                    except Exception:
                        pass

            now_hm = time.strftime("%H:%M")
            rec_id = self.current_record_id or f"{int(time.time() * 1000)}"
            self.current_record_id = rec_id
            play_sec_int = max(12, int(round(self.play_seconds)))
            updated = False

            for item in history:
                if item.get("id") == rec_id:
                    item["play_seconds"] = max(int(item.get("play_seconds", 0) or 0), play_sec_int)
                    item["time_str"] = now_hm
                    if not item.get("start_time_str") and self.start_time_str:
                        item["start_time_str"] = self.start_time_str
                    if self.current_meta.get("cover"):
                        item["cover"] = self.current_meta["cover"]
                    if self.current_meta.get("platform"):
                        item["platform"] = self.current_meta["platform"]
                    updated = True
                    break

            if not updated:
                record = {
                    "id": rec_id,
                    "title": self.current_meta.get("title", ""),
                    "artist": self.current_meta.get("artist", ""),
                    "album": self.current_meta.get("album", ""),
                    "platform": self.current_meta.get("platform", ""),
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "start_time_str": self.start_time_str or now_hm,
                    "time_str": now_hm,
                    "play_seconds": play_sec_int,
                    "cover": self.current_meta.get("cover", "")
                }
                history.insert(0, record)
                if is_first:
                    log_bridge(f"记录有效收听足迹: {record['title']} - {record['artist']}")

            import shutil
            with open(tmp_path, "w", encoding="utf-8") as wf:
                json.dump(history, wf, ensure_ascii=False, indent=2)
            if os.path.isfile(filepath) and os.path.getsize(filepath) > 0:
                try:
                    shutil.copy2(filepath, bak_path)
                except Exception:
                    pass
            os.replace(tmp_path, filepath)

            try:
                exe_hist = os.path.join(EXE_BASE_DIR, "history")
                if os.path.isdir(exe_hist):
                    m_fp = os.path.join(exe_hist, f"history_{today_str}.json")
                    m_tmp = m_fp + ".tmp"
                    with open(m_tmp, "w", encoding="utf-8") as mwf:
                        json.dump(history, mwf, ensure_ascii=False, indent=2)
                    os.replace(m_tmp, m_fp)
            except Exception:
                pass

        except Exception as e:
            log_bridge(f"保存听歌足迹异常: {e}")

def get_friendly_app_name(raw_app: str) -> str:
    if not raw_app:
        return "系统媒体"

    a = str(raw_app).lower()

    if "spotify" in a:
        return "Spotify"

    if "cloudmusic" in a or "netease" in a or "163" in a:
        return "网易云音乐"

    if "qqmusic" in a or "qq" in a:
        return "QQ音乐"

    if "kugou" in a:
        return "酷狗音乐"

    if "kuwo" in a:
        return "酷我音乐"

    if "apple" in a or "itunes" in a:
        return "Apple Music"

    if "foobar" in a:
        return "Foobar2000"

    if "aimp" in a:
        return "AIMP"

    if "potplayer" in a:
        return "PotPlayer"

    if any(k in a for k in ("chrome", "msedge", "edge", "firefox", "browser", "brave", "opera", "vivaldi")):
        return "浏览器媒体"

    clean = str(raw_app).strip()

    if clean.lower().endswith(".exe"):
        clean = clean[:-4]

    return clean or "系统媒体"

get_system_theme = read_windows_theme_and_accent
DAILY_TRACKER = DailyListeningTracker()

def get_history_dates() -> list:
    today_str = time.strftime("%Y-%m-%d")
    dates = {today_str}
    candidate_dirs = [
        HISTORY_DIR,
        os.path.join(EXE_BASE_DIR, "history"),
        os.path.join(os.getenv("LOCALAPPDATA", ""), "ThefenMediaPlayer", "history"),
        os.path.join(os.getenv("LOCALAPPDATA", ""), "Programs", "ThefenMediaPlayer", "history")
    ]
    for d in candidate_dirs:
        if not d or not os.path.isdir(d):
            continue
        try:
            for fn in os.listdir(d):
                if fn.lower().startswith("history_") and fn.lower().endswith(".json"):
                    dt = fn[8:-5]
                    if len(dt) == 10 and dt.count("-") == 2:
                        dates.add(dt)
        except Exception:
            pass
    return sorted(list(dates), reverse=True)

def get_today_recap_data(target_platform: str = None, target_date: str = None) -> dict:
    today_str = time.strftime("%Y-%m-%d")
    query_date_str = target_date if (target_date and str(target_date).strip()) else today_str
    raw_records = []
    seen_ids = set()
    found_date_str = query_date_str

    # 多路径搜索历史日结：用户数据目录、程序根目录、安装目录全覆盖
    candidate_dirs = [
        HISTORY_DIR,
        os.path.join(EXE_BASE_DIR, "history"),
        os.path.join(os.getenv("LOCALAPPDATA", ""), "ThefenMediaPlayer", "history"),
        os.path.join(os.getenv("LOCALAPPDATA", ""), "Programs", "ThefenMediaPlayer", "history")

    ]

    for d in candidate_dirs:
        if not d or not os.path.isdir(d):
            continue

        filepath = os.path.join(d, f"history_{query_date_str}.json")

        if os.path.isfile(filepath):
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    recs = json.load(f)

                for r in recs:
                    rid = r.get("id") or f"{r.get('timestamp')}_{r.get('title')}_{r.get('artist')}"

                    if rid not in seen_ids:
                        seen_ids.add(rid)
                        raw_records.append(r)

            except Exception:
                pass

    # 若今天完全没有记录（例如刚完成安装初次启动），自动查找最近有记录的历史日期，确保能够识别到用户的足迹

    if not raw_records and not target_date:
        all_hist_files = []

        for d in candidate_dirs:
            if not d or not os.path.isdir(d):
                continue

            for fn in os.listdir(d):
                if fn.lower().startswith("history_") and fn.lower().endswith(".json"):
                    all_hist_files.append(os.path.join(d, fn))

        if all_hist_files:
            all_hist_files.sort(reverse=True)
            latest_file = all_hist_files[0]

            try:
                base_fn = os.path.basename(latest_file)
                found_date_str = base_fn.replace("history_", "").replace(".json", "")

                with open(latest_file, "r", encoding="utf-8") as f:
                    recs = json.load(f)

                for r in recs:
                    rid = r.get("id") or f"{r.get('timestamp')}_{r.get('title')}_{r.get('artist')}"

                    if rid not in seen_ids:
                        seen_ids.add(rid)
                        raw_records.append(r)

            except Exception:
                pass

    # 包含当前正在收听的曲目（实时呈现动态足迹）

    if query_date_str == today_str and LATEST_SMTC_STATE and LATEST_SMTC_STATE.get("active") and LATEST_SMTC_STATE.get("title"):
        cur_t = str(LATEST_SMTC_STATE.get("title", "")).strip()
        cur_a = str(LATEST_SMTC_STATE.get("artist", "")).strip()
        cur_plat = get_friendly_app_name(LATEST_SMTC_STATE.get("app", "系统媒体"))
        cur_pos_sec = max(15, int(LATEST_SMTC_STATE.get("position_ms", 0) // 1000))
        cur_time = time.strftime("%H:%M")

        if cur_t:
            if raw_records and raw_records[0].get("title") == cur_t and raw_records[0].get("artist") == cur_a:
                raw_records[0]["play_seconds"] = max(raw_records[0].get("play_seconds", 15), cur_pos_sec)
                raw_records[0]["time_str"] = cur_time

            else:
                live_record = {
                    "title": cur_t,
                    "artist": cur_a,
                    "album": LATEST_SMTC_STATE.get("album", ""),
                    "platform": cur_plat,
                    "cover": LATEST_SMTC_STATE.get("cover") or LATEST_SMTC_STATE.get("smtc_cover") or "",
                    "play_seconds": cur_pos_sec,
                    "time_str": cur_time,
                    "date_str": today_str,
                    "is_live": True

                }
                raw_records.insert(0, live_record)

    for r in raw_records:
        if r.get("platform"):
            r["platform"] = get_friendly_app_name(r["platform"])

    platforms = sorted(list(set(r.get("platform") for r in raw_records if r.get("platform"))))

    if not platforms:
        platforms = ["全部媒体"]

    elif "全部媒体" not in platforms:
        platforms.insert(0, "全部媒体")

    # 若未指定平台，优先默认使用播放页当前锁定的媒体
    selected_platform = "全部媒体"

    if target_platform is None or target_platform == "":
        locked_app = ""

        if LATEST_SETTINGS and isinstance(LATEST_SETTINGS, dict):
            locked_app = LATEST_SETTINGS.get("lockedMediaApp", "")

        if not locked_app and os.path.isfile(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    c = json.load(f)

                locked_app = c.get("settings", c).get("lockedMediaApp", "")

            except Exception:
                pass

        if locked_app:
            friendly_locked = get_friendly_app_name(locked_app)

            for p in platforms:
                if p != "全部媒体" and (p.lower() == friendly_locked.lower() or friendly_locked.lower() in p.lower() or p.lower() in friendly_locked.lower()):
                    selected_platform = p
                    break

    elif target_platform not in ("all", "全部", "全部媒体"):
        selected_platform = target_platform

    if selected_platform and selected_platform not in ("all", "全部", "全部媒体"):
        filter_records = [r for r in raw_records if r.get("platform") == selected_platform]

        if not filter_records and raw_records:
            # 关键保障：若锁定平台在今日暂无播放，但存在其他平台的收听记录，自动回退展示“全部媒体”，确保记录绝不落空！
            filter_records = raw_records
            selected_platform = "全部媒体"

    else:
        filter_records = raw_records
        selected_platform = "全部媒体"

    # 1. 歌曲智能去重与聚合：同一首歌一两分钟内的多条记录合并累加播放时长，杜绝重复罗列
    song_map = {}
    song_order = []
    all_time_minutes = []

    for r in filter_records:
        t = str(r.get("title", "未知曲目")).strip()
        a = str(r.get("artist", "未知歌手")).strip()
        sec = int(r.get("play_seconds", 30) or 30)
        t_str = str(r.get("time_str", "")).strip() or time.strftime("%H:%M")
        cov = r.get("cover") or ""
        plat = r.get("platform") or "系统媒体"
        album = r.get("album") or ""

        # 记录收听时间区间（起止分钟数，并严格限制不超过当前系统时间）

        if ":" in t_str:
            try:
                parts = t_str.split(":")
                end_m = int(parts[0]) * 60 + int(parts[1])
                dur_m = max(1, int(round(sec / 60.0)))
                st_str = str(r.get("start_time_str", "")).strip()

                if ":" in st_str:
                    sp = st_str.split(":")
                    start_m = int(sp[0]) * 60 + int(sp[1])

                else:
                    start_m = max(0, end_m - dur_m)

                if start_m > end_m:
                    start_m = end_m

                all_time_minutes.append((start_m, end_m))

            except Exception:
                pass

        key = f"{t.lower()}___{a.lower()}"

        if key not in song_map:
            item = {
                "title": t,
                "artist": a,
                "album": album,
                "platform": plat,
                "cover": cov,
                "total_seconds": sec,
                "play_count": 1,
                "last_time": t_str,
                "time_str": t_str

            }
            song_map[key] = item
            song_order.append(item)

        else:
            existing = song_map[key]
            existing["total_seconds"] += sec
            existing["play_count"] += 1

            if not existing.get("cover") and cov:
                existing["cover"] = cov

            if t_str:
                existing["last_time"] = t_str
                existing["time_str"] = t_str

    # 2. 为每首歌曲生成可读的当天累计收听时长

    def _fmt_dur(seconds):
        if seconds <= 0:
            return "未播放"
        elif seconds >= 3600:
            h = seconds // 3600
            m = (seconds % 3600) // 60
            return f"{h}小时{m}分钟"
        elif seconds >= 60:
            return f"{max(1, seconds // 60)}分钟"
        else:
            return f"{seconds}秒"

    for item in song_order:
        item["duration_desc"] = _fmt_dur(item["total_seconds"])

    # 3. 严格按当天收听时长从长到短排序
    sorted_tracks = sorted(song_order, key=lambda x: x["total_seconds"], reverse=True)

    # 4. 最长播放歌曲信息

    if sorted_tracks:
        longest = sorted_tracks[0]
        longest_track_info = {
            "title": longest["title"],
            "artist": longest["artist"],
            "cover": longest["cover"],
            "duration_desc": longest["duration_desc"],
            "seconds": longest["total_seconds"]

        }

    else:
        longest_track_info = {
            "title": "-",
            "artist": "-",
            "cover": "",
            "duration_desc": "未播放",
            "seconds": 0

        }

        # 5. 专注时段分析：保存并展示多个集中收听时间段，严格截断在当前系统时间（或模拟时钟）以内，绝不超出当前时间

    sim_enabled = False
    sim_h = 12
    sim_m = 0

    if LATEST_SETTINGS and isinstance(LATEST_SETTINGS, dict):
        sim_enabled = bool(LATEST_SETTINGS.get("debugSimTimeEnabled", False))

        if sim_enabled:
            try:
                sim_h = int(LATEST_SETTINGS.get("debugSimTimeHour", 12))
                sim_m = int(LATEST_SETTINGS.get("debugSimTimeMinute", 0))

            except Exception:
                sim_h, sim_m = 12, 0

    elif os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as _cf:
                _c = json.load(_cf)

            _s = _c.get("settings", _c)
            sim_enabled = bool(_s.get("debugSimTimeEnabled", False))

            if sim_enabled:
                sim_h = int(_s.get("debugSimTimeHour", 12))
                sim_m = int(_s.get("debugSimTimeMinute", 0))

        except Exception:
            pass

    if sim_enabled:
        now_min_cap = sim_h * 60 + sim_m
        sim_time_dict = {"enabled": True, "hour": sim_h, "minute": sim_m}

    else:
        now_lt = time.localtime()
        now_min_cap = now_lt.tm_hour * 60 + now_lt.tm_min
        sim_time_dict = {"enabled": False, "hour": now_lt.tm_hour, "minute": now_lt.tm_min}

    all_time_minutes.sort(key=lambda x: x[0])
    focus_slots = []

    if all_time_minutes:
        cur_start, cur_end = all_time_minutes[0]
        cur_start = min(cur_start, now_min_cap)
        cur_end = min(max(cur_start, cur_end), now_min_cap)

        for st_m, ed_m in all_time_minutes[1:]:
            st_m = min(st_m, now_min_cap)
            ed_m = min(max(st_m, ed_m), now_min_cap)

            # 相邻时间段间隔在 30 分钟以内归为同一连续专注时段

            if st_m - cur_end <= 30:
                cur_end = max(cur_end, ed_m)

            else:
                s_h, s_m = divmod(max(0, min(1439, cur_start)), 60)
                e_h, e_m = divmod(max(0, min(now_min_cap, cur_end)), 60)
                slot_str = f"{s_h:02d}:{s_m:02d}-{e_h:02d}:{e_m:02d}"

                if slot_str not in focus_slots:
                    focus_slots.append(slot_str)

                cur_start = st_m
                cur_end = ed_m

        s_h, s_m = divmod(max(0, min(1439, cur_start)), 60)
        e_h, e_m = divmod(max(0, min(now_min_cap, cur_end)), 60)
        slot_str = f"{s_h:02d}:{s_m:02d}-{e_h:02d}:{e_m:02d}"

        if slot_str not in focus_slots:
            focus_slots.append(slot_str)

    if focus_slots:
        slots_display = " · ".join(focus_slots[:3])

    else:
        slots_display = "全天间歇倾听"

    total_unique_tracks = len(sorted_tracks)
    total_seconds = sum(t["total_seconds"] for t in sorted_tracks)
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60

    if hours > 0:
        duration_desc = f"{hours}小时{minutes}分钟"
    elif total_seconds > 0:
        duration_desc = f"{max(1, minutes)}分钟"
    else:
        duration_desc = "未播放"

    artist_counts = {}

    for r in filter_records:
        a = str(r.get("artist", "")).strip()

        if a and a != "未知歌手":
            artist_counts[a] = artist_counts.get(a, 0) + 1

    top_artist = max(artist_counts.items(), key=lambda x: x[1])[0] if artist_counts else "音乐漫游者"

    return {
        "date": found_date_str,
        "available_dates": get_history_dates(),
        "platforms": platforms,
        "selected_platform": selected_platform,
        "total_tracks": total_unique_tracks,
        "total_seconds": total_seconds,
        "duration_desc": duration_desc,
        "top_artist": top_artist,
        "longest_track": longest_track_info,
        "peak_slot": slots_display,
        "focus_slots": focus_slots,
        "tracks": sorted_tracks[:60],
        "sim_time": sim_time_dict

    }

EMPTY_IDLE_STATE = {
    "active": False,
    "is_playing": False,
    "app": "",
    "title": "",
    "artist": "",
    "album": "",
    "position_ms": 0,
    "duration_ms": 0,
    "can_play_pause": True,
    "can_previous": True,
    "can_next": True,
    "can_seek": False,
    "can_change_mode": False,
    "smtc_has_timeline": False,
    "timeline_fallback": False,
    "smtc_cover": "",
    "cover": "",
    "yrc": "",
    "lrc": "",
    "tlyric": "",
    "timeline_mode": "无音频",
    "active_sessions": []
}
LATEST_SMTC_STATE = dict(EMPTY_IDLE_STATE)
LATEST_SETTINGS = dict(FACTORY_DEFAULT_SETTINGS)
LATEST_OFFSET_MS = 0
LATEST_THEME_RGB = "96, 205, 255"
LAST_CONFIG_MTIME = 0.0
SYSTEM_GPUS_DATA = {}
TASKBAR_LIVE_STATUS = {"type": "taskbar_status_report", "currentLineWidth": 0, "allocatedWidth": 440, "status": "全显示", "pos": "right"}

# 防止前端主动点击切换后被旧状态瞬间刷回的保护锁时间戳
LOCAL_MODE_CMD_LOCK_UNTIL = 0.0
LAST_KNOWN_REMOTE_MODE = None

# 记录每个 App 是否支持切换播放顺序（强检测缓存）
APP_MODE_SUPPORT_MAP = {}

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

def save_current_settings_to_file():
    global LAST_CONFIG_MTIME
    try:
        cur_file_cfg = {}
        if os.path.isfile(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as rf:
                    cur_file_cfg = json.load(rf)
            except Exception:
                cur_file_cfg = {}
        if not isinstance(cur_file_cfg, dict):
            cur_file_cfg = {}
        cur_file_cfg["version"] = 10
        cur_file_cfg["lastCoverThemeRgb"] = globals().get("LATEST_THEME_RGB", "96, 205, 255")
        cur_file_cfg["lyricOffsetMs"] = globals().get("LATEST_OFFSET_MS", 0)
        cur_file_cfg["settings"] = dict(LATEST_SETTINGS)
        active_p = LATEST_SETTINGS.get("activePresetName") or cur_file_cfg.get("activePresetName", "")
        if active_p:
            cur_file_cfg["activePresetName"] = active_p
            cur_file_cfg["settings"]["activePresetName"] = active_p
            LATEST_SETTINGS["activePresetName"] = active_p
        if safe_write_json_file(CONFIG_FILE, cur_file_cfg):
            LAST_CONFIG_MTIME = os.path.getmtime(CONFIG_FILE)
            inst_cfg = os.path.join(EXE_BASE_DIR, "player_config.json")
            if os.path.abspath(inst_cfg) != os.path.abspath(CONFIG_FILE) and os.path.isdir(EXE_BASE_DIR):
                safe_write_json_file(inst_cfg, cur_file_cfg)
    except Exception as e:
        log_bridge(f"保存配置异常: {e}")

def _load_initial_saved_config():
    global LATEST_SETTINGS, LATEST_OFFSET_MS, LAST_CONFIG_MTIME, PORT, LATEST_THEME_RGB

    try:
        if not os.path.exists(CONFIG_FILE):
            init_cfg = None

            for cand in [
                os.path.join(EXE_BASE_DIR, "thefen_default_presets", "通用默认设置.json"),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "thefen_default_presets", "通用默认设置.json"),
                r"c:\Users\Thecuqf\Desktop\通用默认设置.json"

            ]:
                if os.path.isfile(cand):
                    try:
                        with open(cand, "r", encoding="utf-8") as pf:
                            init_cfg = json.load(pf)

                        break

                    except Exception:
                        pass

            if not init_cfg:
                init_cfg = {"version": 10, "lyricOffsetMs": 0, "settings": FACTORY_DEFAULT_SETTINGS}

            try:
                with open(CONFIG_FILE, "w", encoding="utf-8") as wf:
                    json.dump(init_cfg, wf, ensure_ascii=False, indent=2)

            except Exception:
                pass

        if os.path.exists(CONFIG_FILE):
            LAST_CONFIG_MTIME = os.path.getmtime(CONFIG_FILE)

            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)

            s_dict = cfg.get("settings", cfg)
            if "lastCoverThemeRgb" in cfg and cfg["lastCoverThemeRgb"]:
                LATEST_THEME_RGB = str(cfg["lastCoverThemeRgb"])
            elif isinstance(s_dict, dict) and s_dict.get("lastCoverThemeRgb"):
                LATEST_THEME_RGB = str(s_dict.get("lastCoverThemeRgb"))

            if isinstance(s_dict, dict):
                LATEST_SETTINGS = {**FACTORY_DEFAULT_SETTINGS, **s_dict}

                if s_dict.get("wsPort"):
                    PORT = int(s_dict["wsPort"])

            if "lyricOffsetMs" in cfg:
                LATEST_OFFSET_MS = int(cfg["lyricOffsetMs"])

            elif "lyricOffsetMs" in s_dict:
                LATEST_OFFSET_MS = int(s_dict["lyricOffsetMs"])

    except Exception:
        pass

_load_initial_saved_config()

# ================= 播放器无时间轴（酷狗等）时的单调时钟推算兜底（仅供歌词滚动使用） =================
_BROWSER_TIMELINE_STATE = {
    "song_key": "",
    "last_raw_pos": -1,
    "anchor_pos": 0,
    "anchor_mono": 0.0,
    "is_playing": False
}

def reset_browser_timeline():
    global _BROWSER_TIMELINE_STATE
    _BROWSER_TIMELINE_STATE = {
    "song_key": "",
    "last_raw_pos": -1,
    "anchor_pos": 0,
    "anchor_mono": 0.0,
    "is_playing": False
}

SEEK_LOCK_UNTIL = 0.0

SEEK_TARGET_POS = 0

def compensate_browser_frozen_position(info: dict) -> dict:
    global SEEK_LOCK_UNTIL, SEEK_TARGET_POS
    try:
        if not isinstance(info, dict) or not info.get("active"):
            return info

        raw_pos = int(info.get("position_ms", 0) or 0)
        info["raw_smtc_pos_ms"] = raw_pos
        song_key = f"{info.get('title', '')}__{info.get('artist', '')}"
        now_m = time.monotonic()

        # 强保护：刚执行过 Seek（3.5 秒内）时，坚决防止被未更新或延迟的 SMTC 旧进度（如 0 或跳转前旧时间）拉回
        if now_m < SEEK_LOCK_UNTIL:
            seek_elapsed = now_m - _BROWSER_TIMELINE_STATE.get("anchor_mono", now_m)
            # 在执行 Seek 后的前 450ms 内，SMTC 尚未完成跳转，无论 raw_pos 是多少均坚决维持保护推算
            if seek_elapsed < 0.45 or abs(raw_pos - SEEK_TARGET_POS) > 2500:
                elapsed_ms = int(seek_elapsed * 1000)
                est_pos = SEEK_TARGET_POS + (max(0, elapsed_ms) if info.get("is_playing") else 0)
                dur = int(info.get("duration_ms", 0) or 0)
                if dur > 0 and est_pos > dur:
                    est_pos = dur
                info["position_ms"] = est_pos
                info["timeline_mode"] = "Seek 保护推算中"
                return info
            else:
                SEEK_LOCK_UNTIL = 0.0

        app_name = (info.get("app") or "").lower()
        dur = int(info.get("duration_ms", 0) or 0)
        now_playing = bool(info.get("is_playing"))
        was_playing = bool(_BROWSER_TIMELINE_STATE.get("is_playing", False))

        is_pod = bool(info.get("is_podcast"))
        is_synthetic = (
            is_pod
            or bool(info.get("timeline_fallback"))
            or (info.get("smtc_has_timeline") is False)
            or ("kugou" in app_name)
            or ("cloudmusic" in app_name and dur <= 0 and not info.get("can_seek"))
        )
        # 如果当前是普通歌曲（非播客），且具备正常时长与 Seek 能力，坚决使用真实 SMTC 时间线，绝不进入虚拟时钟
        if not is_pod and info.get("can_seek") and dur > 0:
            is_synthetic = False

        if song_key != _BROWSER_TIMELINE_STATE.get("song_key"):
            _BROWSER_TIMELINE_STATE.update({
                "song_key": song_key,
                "last_raw_pos": raw_pos,
                "anchor_pos": raw_pos if not is_synthetic else 0,
                "anchor_mono": now_m,
                "is_playing": now_playing,
                "is_synthetic": is_synthetic,
            })
            if is_synthetic:
                info["position_ms"] = 0
                info["timeline_mode"] = "虚拟时钟：初始同步"
                return info
        else:
            _BROWSER_TIMELINE_STATE["is_synthetic"] = is_synthetic

        if is_synthetic:
            # 虚拟时间线架构：针对播客、低版本网易云、酷狗等无时间轴或时间轴锁定播放器，
            # 由伴侣探针自驱连续高精度虚拟时钟，暂停时保持当前进度，继续时顺滑续播，坚决防止暂停重置时间线
            if not now_playing:
                if was_playing:
                    # 播放 -> 暂停瞬间：将播放期间的增量累加到 anchor_pos，防止暂停时进度清零！
                    elapsed_ms = int((now_m - _BROWSER_TIMELINE_STATE["anchor_mono"]) * 1000)
                    _BROWSER_TIMELINE_STATE["anchor_pos"] += max(0, elapsed_ms)
                    _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
                    _BROWSER_TIMELINE_STATE["is_playing"] = False
                pos = _BROWSER_TIMELINE_STATE["anchor_pos"]
                if dur > 0 and pos > dur:
                    pos = dur
                    _BROWSER_TIMELINE_STATE["anchor_pos"] = pos
                info["position_ms"] = pos
                info["timeline_mode"] = "虚拟时钟：已暂停"
            else:
                if not was_playing:
                    # 暂停 -> 播放瞬间：刷新 anchor_mono 为当前时间，从已保持的 anchor_pos 继续向前递增
                    _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
                    _BROWSER_TIMELINE_STATE["is_playing"] = True
                elapsed_ms = int((now_m - _BROWSER_TIMELINE_STATE["anchor_mono"]) * 1000)
                est_pos = _BROWSER_TIMELINE_STATE["anchor_pos"] + max(0, elapsed_ms)
                prev_raw = int(_BROWSER_TIMELINE_STATE.get("last_raw_pos", 0) or 0)
                if prev_raw > 15000 and 0 < raw_pos < 3000:
                    est_pos = raw_pos
                    _BROWSER_TIMELINE_STATE["anchor_pos"] = raw_pos
                    _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
                    _BROWSER_TIMELINE_STATE["last_raw_pos"] = raw_pos
                    _BROWSER_TIMELINE_STATE["zero_glitch_count"] = 0
                elif prev_raw > 15000 and raw_pos == 0:
                    z_cnt = int(_BROWSER_TIMELINE_STATE.get("zero_glitch_count", 0)) + 1
                    _BROWSER_TIMELINE_STATE["zero_glitch_count"] = z_cnt
                    if z_cnt >= 2 or (dur > 0 and est_pos >= dur - 2500):
                        est_pos = 0
                        _BROWSER_TIMELINE_STATE["anchor_pos"] = 0
                        _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
                        _BROWSER_TIMELINE_STATE["last_raw_pos"] = 0
                        _BROWSER_TIMELINE_STATE["zero_glitch_count"] = 0
                elif raw_pos > 0:
                    _BROWSER_TIMELINE_STATE["last_raw_pos"] = raw_pos
                    _BROWSER_TIMELINE_STATE["zero_glitch_count"] = 0

                is_repeat_one = (info.get("remote_mode") == "repeat-one") or (LATEST_SETTINGS.get("playOrderMode") == "repeat-one")
                if dur > 0 and est_pos >= dur:
                    if is_repeat_one:
                        est_pos = est_pos % dur
                        _BROWSER_TIMELINE_STATE["anchor_pos"] = est_pos
                        _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
                        info["position_ms"] = est_pos
                        info["timeline_mode"] = "虚拟时钟：单曲循环续播"
                        return info
                    else:
                        est_pos = dur
                        _BROWSER_TIMELINE_STATE["anchor_pos"] = dur
                        _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
                info["position_ms"] = est_pos
                info["timeline_mode"] = "虚拟时钟：自驱动合流"
            return info

        if not now_playing:
            if was_playing:
                elapsed_ms = int((now_m - _BROWSER_TIMELINE_STATE["anchor_mono"]) * 1000)
                _BROWSER_TIMELINE_STATE["anchor_pos"] += max(0, elapsed_ms)
                _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
            _BROWSER_TIMELINE_STATE.update({
                "last_raw_pos": raw_pos,
                "anchor_pos": raw_pos if raw_pos > 0 else _BROWSER_TIMELINE_STATE["anchor_pos"],
                "anchor_mono": now_m,
                "is_playing": False,
                "zero_glitch_count": 0,
            })
            info["position_ms"] = _BROWSER_TIMELINE_STATE["anchor_pos"] if raw_pos == 0 else raw_pos
            info["timeline_mode"] = "已暂停"
        else:
            if not was_playing:
                if raw_pos > 0 and abs(raw_pos - _BROWSER_TIMELINE_STATE["anchor_pos"]) > 350:
                    _BROWSER_TIMELINE_STATE["anchor_pos"] = raw_pos
                _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
                _BROWSER_TIMELINE_STATE["is_playing"] = True
            elapsed_ms = int((now_m - _BROWSER_TIMELINE_STATE["anchor_mono"]) * 1000)
            est_pos = _BROWSER_TIMELINE_STATE["anchor_pos"] + max(0, elapsed_ms)
            if dur > 0 and est_pos > dur:
                est_pos = dur

            if raw_pos == 0 and est_pos > 3000:
                z_cnt = int(_BROWSER_TIMELINE_STATE.get("zero_glitch_count", 0)) + 1
                _BROWSER_TIMELINE_STATE["zero_glitch_count"] = z_cnt
                if z_cnt < 4:
                    info["position_ms"] = est_pos
                    info["timeline_mode"] = "时钟抗归零保护中"
                    return info
            else:
                _BROWSER_TIMELINE_STATE["zero_glitch_count"] = 0

            diff = raw_pos - est_pos
            if abs(raw_pos - _BROWSER_TIMELINE_STATE["last_raw_pos"]) <= 5:
                info["position_ms"] = est_pos
                info["timeline_mode"] = "时钟插值推算中"
            elif -350 <= diff < 0:
                # SMTC 轻微滞后或量化回摆：绝不拉退时间线，保持本地单调递增时钟
                _BROWSER_TIMELINE_STATE["last_raw_pos"] = raw_pos
                info["position_ms"] = est_pos
                info["timeline_mode"] = "时钟抗抖动保持中"
            elif -1200 <= diff < -350:
                # 本地时钟明显超前于真实 SMTC 进度（如缓冲/音频延迟）：平滑回拉收敛至真实位置
                pulled_pos = int(round(est_pos + diff * 0.45))
                _BROWSER_TIMELINE_STATE.update({
                    "last_raw_pos": raw_pos,
                    "anchor_pos": pulled_pos,
                    "anchor_mono": now_m,
                    "is_playing": True,
                    "zero_glitch_count": 0,
                })
                info["position_ms"] = pulled_pos
                info["timeline_mode"] = "时钟平滑回拉校准"
            else:
                _BROWSER_TIMELINE_STATE.update({
                    "last_raw_pos": raw_pos,
                    "anchor_pos": raw_pos,
                    "anchor_mono": now_m,
                    "is_playing": True,
                    "zero_glitch_count": 0,
                })
                info["position_ms"] = raw_pos
                info["timeline_mode"] = "SMTC 活跃更新"

        return info

    except Exception as e:
        log_bridge(f"时间线合流推算异常: {e}")
        return info

def _start_autostart_watcher():
    try:
        def _sync_reg(enabled: bool):
            try:
                if getattr(sys, "frozen", False):
                    base_dir = os.path.dirname(os.path.abspath(sys.executable))
                    main_exe = os.path.join(base_dir, "AuraPrism.exe")
                    if not os.path.isfile(main_exe):
                        main_exe = os.path.join(base_dir, "ThefenMediaPlayer.exe")
                    if not os.path.isfile(main_exe):
                        main_exe = os.path.abspath(sys.executable)
                    cmd = f'"{main_exe}" --autostart'
                else:
                    base_dir = os.path.dirname(os.path.abspath(__file__))
                    main_py = os.path.join(base_dir, "app_main.py")
                    pyw = sys.executable.replace("python.exe", "pythonw.exe")
                    if not os.path.isfile(pyw):
                        pyw = sys.executable
                    cmd = f'"{pyw}" "{main_py}" --autostart'
                run_key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key_path, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
                    if enabled:
                        winreg.SetValueEx(k, "AuraPrism", 0, winreg.REG_SZ, cmd)
                        try:
                            winreg.DeleteValue(k, "ThefenMediaPlayer")
                        except Exception:
                            pass
                    else:
                        try:
                            winreg.DeleteValue(k, "AuraPrism")
                        except OSError:
                            pass
                        try:
                            winreg.DeleteValue(k, "ThefenMediaPlayer")
                        except OSError:
                            pass
            except Exception:
                pass

        def _watch_loop():
            last_state = None
            while True:
                try:
                    cur_state = None
                    if "LATEST_SETTINGS" in globals() and isinstance(LATEST_SETTINGS, dict) and "autoStartOnBoot" in LATEST_SETTINGS:
                        cur_state = bool(LATEST_SETTINGS.get("autoStartOnBoot", False))
                    elif "CONFIG_FILE" in globals() and os.path.isfile(CONFIG_FILE):
                        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        s = data.get("settings", data) if isinstance(data, dict) else {}
                        cur_state = bool(s.get("autoStartOnBoot", False))
                    if cur_state is not None and cur_state != last_state:
                        last_state = cur_state
                        _sync_reg(cur_state)
                except Exception:
                    pass
                time.sleep(0.5)

        threading.Thread(target=_watch_loop, daemon=True).start()
    except Exception:
        pass

_start_autostart_watcher()

def log_bridge(msg: str):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] [Bridge] {msg}\n")
    except Exception:
        pass

def register_host_command_handler(handler):
    global HOST_CMD_HANDLER
    HOST_CMD_HANDLER = handler

def get_free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

UDP_CTRL_PORT = get_free_udp_port()
PARENT_PID = os.getpid()

def send_udp_to_ps(msg: str):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(msg.encode("utf-8"), ("127.0.0.1", UDP_CTRL_PORT))
    except Exception:
        pass

def is_music_process_running(app_hint: str = "") -> bool:
    try:
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        TH32CS_SNAPPROCESS = 0x00000002
        class PROCESSENTRY32(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_char * 260)
            ]
        hSnapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if hSnapshot == -1:
            return False
        entry = PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
        success = kernel32.Process32First(hSnapshot, ctypes.byref(entry))
        clean_hint = ""
        if app_hint:
            clean_hint = app_hint.lower().replace(".exe", "").strip()
            if "\\" in clean_hint or "/" in clean_hint:
                clean_hint = os.path.basename(clean_hint)
        if clean_hint:
            if "spotify" in clean_hint:
                target_patterns = ["spotify.exe"]
            elif "cloudmusic" in clean_hint or "netease" in clean_hint:
                target_patterns = ["cloudmusic.exe"]
            elif "qqmusic" in clean_hint:
                target_patterns = ["qqmusic.exe"]
            elif "kugou" in clean_hint:
                target_patterns = ["kugou.exe"]
            elif "kuwo" in clean_hint or "kwmusic" in clean_hint:
                target_patterns = ["kwmusic.exe", "kuwo.exe"]
            elif "applemusic" in clean_hint:
                target_patterns = ["applemusic.exe"]
            elif "musicbee" in clean_hint:
                target_patterns = ["musicbee.exe"]
            elif "foobar" in clean_hint:
                target_patterns = ["foobar2000.exe"]
            elif "yesplaymusic" in clean_hint:
                target_patterns = ["yesplaymusic.exe"]
            elif "listen1" in clean_hint:
                target_patterns = ["listen1.exe"]
            else:
                target_patterns = [f"{clean_hint}.exe", clean_hint]
        else:
            target_patterns = [
                "cloudmusic.exe", "qqmusic.exe", "kugou.exe", "kwmusic.exe", "kuwo.exe",
                "spotify.exe", "applemusic.exe", "musicbee.exe", "foobar2000.exe", "yesplaymusic.exe", "listen1.exe"
            ]
        found = False
        while success:
            exe_name = entry.szExeFile.decode("gbk", errors="ignore").lower()
            if any(p == exe_name or (not p.endswith(".exe") and p in exe_name) for p in target_patterns):
                found = True
                break
            success = kernel32.Process32Next(hSnapshot, ctypes.byref(entry))
        kernel32.CloseHandle(hSnapshot)
        return found
    except Exception:
        return False

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://music.163.com/"

}
NON_MUSIC_APP_BLACKLIST_RE = re.compile(
    r"(chrome|msedge|firefox|brave|opera|vivaldi|safari|waterfox|thorium|arc|360se|360chrome|qqbrowser|"
    r"sogouexplorer|ucbrowser|maxthon|centbrowser|liebao|twinkstar|quark|iexplore|webview|"
    r"wechat|weixin|wxwork|qq\.exe|tim\.exe|dingtalk|feishu|lark|telegram|discord|slack|skype|zoom|teams|"
    r"bilibili|douyin|kuaishou|iqiyi|youku|qqlive|tencentvideo|potplayer|mpv|vlc|mpc-hc|mpc-be|"
    r"baidunetdisk|aliyunpan|thunder|steam|epicgames|obs64|obs32|snipaste|explorer\.exe)",
    re.IGNORECASE

)
KNOWN_MUSIC_PLATFORMS_RE = re.compile(
    r"(cloudmusic|netease|qqmusic|kugou|kuwo|spotify|applemusic|itunes|foobar|aimp|musicbee|"
    r"yesplaymusic|lx-music|lxmusic|saltplayer|cider|dopamine|harmonoid|audirvana|roon|tidal|deezer|qobuz|"
    r"winamp|mediamonkey|zunemusic|groove|listen1|feeluown|hyplayer|lyricify|spotube|nuclear|tauon|"
    r"deadbeef|strawberry|clementine|amarok|elisa|amberol|gapless|museeks|sonixd|feishin|supersonic|navidrome)",
    re.IGNORECASE

)
MULTILANG_MUSIC_WORDS_RE = re.compile(
    r"(music|player|audio|song|lyric|melody|tune|sound|chord|beat|rhythm|symphony|acoustic|vocal|vinyl|jukebox|listen|radio|"
    r"音乐|音樂|播放|歌词|歌詞|听歌|聽歌|唱片|曲|音|唱|歌|乐|樂|声|聲|律|弦|"
    r"音楽|ミュージック|プレイヤー|プレーヤー|うた|ウタ|"
    r"음악|플레이어|뮤직|노래|소리|"
    r"musique|musik|música|musica|lecteur|reproductor|музыка|плеер|suono|klang|chanson)",
    re.IGNORECASE

)

def is_valid_music_app(app_id: str, app_display_name: str = "") -> bool:
    combined = f"{app_id or ''} {app_display_name or ''}".strip()

    if not combined:
        return True

    if KNOWN_MUSIC_PLATFORMS_RE.search(combined):
        return True

    if NON_MUSIC_APP_BLACKLIST_RE.search(combined):
        return False

    if MULTILANG_MUSIC_WORDS_RE.search(combined):
        return True

    return True

PODCAST_APP_RE = re.compile(r"(xiaoyuzhou|ximalaya|喜马拉雅|小宇宙|podcast|applepodcasts|googlepodcasts|overcast|pocketcasts|castbox|spotify.*podcast)", re.IGNORECASE)
PODCAST_STRICT_RE = re.compile(r"(播客|有声书|听书|相声|评书|广播剧|故事会|电台节目|podcast|audiobook|talkshow|ep\.\d+|vol\.\d+|第\d+期)", re.IGNORECASE)

def is_strict_podcast(title: str, artist: str, album: str, app_id: str, duration_ms: int = 0) -> bool:
    combined = f"{title or ''} {artist or ''} {album or ''} {app_id or ''}"
    if PODCAST_APP_RE.search(app_id or ""):
        return True
    if PODCAST_STRICT_RE.search(combined):
        return True
    if duration_ms >= 1500000:
        return True
    return False

# ================= PowerShell SMTC 原生桥接 =================
PS_SMTC_SCRIPT_TEMPLATE = r"""

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ErrorActionPreference = "SilentlyContinue"

$ctrlPort = __UDP_PORT__

$parentPid = __PARENT_PID__

Add-Type -AssemblyName System.Runtime.WindowsRuntime

$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]

$null = [Windows.Media.MediaPlaybackAutoRepeatMode, Windows.Media, ContentType = WindowsRuntime]

$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]

$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]

$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {

    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'

})[0]

$asStreamMethod = ([System.IO.WindowsRuntimeStreamExtensions].GetMethods() | Where-Object {

    $_.Name -eq 'AsStream' -and $_.GetParameters().Count -eq 1

})[0]

function Await($WinRtTask, $ResultType) {

    if (-not $WinRtTask) { return $null }

    try {

        $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)

        $netTask = $asTask.Invoke($null, @($WinRtTask))

        if ($netTask.Wait(1200)) { return $netTask.Result }

    } catch {}

    return $null

}

$udp = New-Object System.Net.Sockets.UdpClient($ctrlPort)

$udp.Client.ReceiveTimeout = 5

$ep = New-Object System.Net.IPEndPoint([System.Net.IPAddress]::Loopback, 0)

$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])

$lastThumbKey = ""

$cachedThumbB64 = ""

$lastSentThumbKey = ""

$keyFirstSeenAt = [DateTimeOffset]::UtcNow

$lastSeekMs = -1

$lastSeekTime = [DateTimeOffset]::MinValue

$lastTimelineKey = ""

$lastTimelinePlaying = $false

$timelineAnchorGuard = [DateTimeOffset]::UtcNow

# 封面写入的临时文件路径（由 Python 在生成脚本时注入），避免单行 JSON 超过 readline 的 64KB 限制

$thumbTmpFile = "__THUMB_TMP_FILE__"

$knownMusicPattern = "(cloudmusic|netease|spotify|qqmusic|kugou|kuwo|applemusic|music\.ui|foobar|aimp|musicbee|yesplaymusic|listen1|feeluown|hyplayer|lyricify|deadbeef|strawberry|clementine)"

$nonMusicPattern = "(chrome|msedge|firefox|brave|opera|vivaldi|safari|arc|360se|360chrome|qqbrowser|sogouexplorer|wechat|weixin|wxwork|qq\.exe|tim\.exe|dingtalk|feishu|telegram|discord|bilibili|potplayer|vlc)"

$global:lastActiveSmtcApp = ""

$global:lockedMediaApp = "__INIT_LOCKED_MEDIA__"

function Get-ActiveSessionsSnapshot {
    $res = @()
    if ($global:allSmtcSessions) {
        foreach ($s_item in $global:allSmtcSessions) {
            if ($s_item) {
                $s_app = ("" + $s_item.SourceAppUserModelId)
                if (-not [string]::IsNullOrWhiteSpace($s_app)) {
                    try {
                        $s_pb = $s_item.GetPlaybackInfo()
                        $s_isP = ($s_pb -and $s_pb.PlaybackStatus -eq [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus]::Playing)
                    } catch {
                        $s_isP = $false
                    }
                    $s_isLocked = ($global:lockedMediaApp -ne "" -and $s_app.ToLower().Contains($global:lockedMediaApp.ToLower()))
                    $res += @{
                        id = $s_app
                        is_playing = [bool]$s_isP
                        is_locked = [bool]$s_isLocked
                    }
                }
            }
        }
    }
    return ,$res
}

function Select-BestSmtcSession($mgr) {

    if (-not $mgr) { return $null }

    $cur = $mgr.GetCurrentSession()

    $all = $mgr.GetSessions()

    $global:allSmtcSessions = $all

    if ($global:lockedMediaApp) {

        if ($all) {

            foreach ($s in $all) {

                if ($s -and (("" + $s.SourceAppUserModelId).ToLower().Contains($global:lockedMediaApp.ToLower()))) {

                    return $s

                }

            }

        }

        if ($cur -and (("" + $cur.SourceAppUserModelId).ToLower().Contains($global:lockedMediaApp.ToLower()))) {

            return $cur

        }

        return $null

    }

    if ($global:preferredMediaApp -and $all) {

        foreach ($s in $all) {

            if ($s -and (("" + $s.SourceAppUserModelId).ToLower().Contains($global:preferredMediaApp.ToLower()))) {

                return $s

            }

        }

    }

    if (-not $cur -and $all -and $all.Count -gt 0) {

        $cur = $all[0]

    }

    if (-not $all -or $all.Count -eq 0) { return $cur }

    if ($all.Count -eq 1) {

        if ($cur) { return $cur }

        return $all[0]

    }

    $bestSession = if ($cur) { $cur } else { $all[0] }

    $bestScore = -999999

    foreach ($s in $all) {

        if (-not $s) { continue }

        $appId = ("" + $s.SourceAppUserModelId).ToLower()

        $score = 0

        $pb = $s.GetPlaybackInfo()

        $tl = $s.GetTimelineProperties()

        # 1. 核心应用类型权重：专用音乐软件享有绝对优先级，压制浏览器与视频软件

        if ($appId -match $knownMusicPattern) {

            $score += 15000

        } elseif ($appId -match $nonMusicPattern) {

            $score -= 15000

        }

        # 2. 会话粘性权重：保持当前正在播放/跟踪的音乐软件，坚决防止拖拽进度条暂停瞬间跳到浏览器等其他进程

        if ($global:lastActiveSmtcApp -and $appId -eq $global:lastActiveSmtcApp) {

            $score += 8000

        } elseif ($cur -and $s.SourceAppUserModelId -eq $cur.SourceAppUserModelId) {

            $score += 2000

        }

        # 3. 播放状态与时间轴功能

        if ($pb -and $pb.PlaybackStatus -eq [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus]::Playing) {

            $score += 2000

        }

        if ($tl -and $tl.EndTime.TotalMilliseconds -gt 0) {

            $score += 1000

        }

        if ($pb -and $pb.Controls -and $pb.Controls.IsPlaybackPositionEnabled -eq $true) {

            $score += 800

        }

        if ($tl -and $tl.Position.TotalMilliseconds -gt 0) {

            $score += 300

        }

        if ($score -gt $bestScore) {

            $bestScore = $score

            $bestSession = $s

        }

    }

    if ($bestSession) {

        $global:lastActiveSmtcApp = ("" + $bestSession.SourceAppUserModelId).ToLower()

    }

    return $bestSession

}

function Apply-PlayMode($session, $targetMode) {

    if (-not $session) { return $false }

    $modeOk = $false

    try {

        $pb = $session.GetPlaybackInfo()

        # 只要没有开放 Repeat 或 Shuffle 控制，说明该播放器不支持外部切换模式

        if (-not ($pb -and $pb.Controls -and ($pb.Controls.IsRepeatEnabled -eq $true -or $pb.Controls.IsShuffleEnabled -eq $true))) {

            return $false

        }

        if ($targetMode -eq "shuffle") {

            # 开启随机播放：若当前处于单曲循环(Track)，先切换为 List，再开启随机

            if ($pb -and $pb.AutoRepeatMode -eq [Windows.Media.MediaPlaybackAutoRepeatMode]::Track) {

                $null = Await ($session.TryChangeAutoRepeatModeAsync([Windows.Media.MediaPlaybackAutoRepeatMode]::List)) ([bool])

                Start-Sleep -Milliseconds 80

            }

            $res = Await ($session.TryChangeShuffleActiveAsync($true)) ([bool])

            if ($res -eq $true) {

                $modeOk = $true

            } else {

                Start-Sleep -Milliseconds 100

                $pb2 = $session.GetPlaybackInfo()

                if ($pb2 -and $pb2.IsShuffleActive -eq $true) { $modeOk = $true }

            }

        } elseif ($targetMode -eq "repeat-one") {

            # 单曲循环：先关随机，再设置 Track

            if ($pb -and $pb.IsShuffleActive -eq $true) {

                $null = Await ($session.TryChangeShuffleActiveAsync($false)) ([bool])

                Start-Sleep -Milliseconds 80

            }

            $res = Await ($session.TryChangeAutoRepeatModeAsync([Windows.Media.MediaPlaybackAutoRepeatMode]::Track)) ([bool])

            if ($res -eq $true) {

                $modeOk = $true

            } else {

                Start-Sleep -Milliseconds 100

                $pb2 = $session.GetPlaybackInfo()

                if ($pb2 -and $pb2.AutoRepeatMode -eq [Windows.Media.MediaPlaybackAutoRepeatMode]::Track) { $modeOk = $true }

            }

        } elseif ($targetMode -eq "sequential") {

            # 顺序播放（仅播放一遍不循环）：先关随机

            if ($pb -and $pb.IsShuffleActive -eq $true) {

                $null = Await ($session.TryChangeShuffleActiveAsync($false)) ([bool])

                Start-Sleep -Milliseconds 80

            }

            $res = Await ($session.TryChangeAutoRepeatModeAsync([Windows.Media.MediaPlaybackAutoRepeatMode]::None)) ([bool])

            if ($res -eq $true) {

                $modeOk = $true

            } else {

                # 针对 Spotify 等仅支持三态(List/Track/Shuffle)而不支持 None 的播放器：

                # 既然用户请求非随机非单曲播放，回退设置 List 列表循环，平滑完成切换

                $resList = Await ($session.TryChangeAutoRepeatModeAsync([Windows.Media.MediaPlaybackAutoRepeatMode]::List)) ([bool])

                if ($resList -eq $true) {

                    $modeOk = $true

                } else {

                    Start-Sleep -Milliseconds 100

                    $pb2 = $session.GetPlaybackInfo()

                    if ($pb2 -and ($pb2.AutoRepeatMode -eq [Windows.Media.MediaPlaybackAutoRepeatMode]::None -or $pb2.AutoRepeatMode -eq [Windows.Media.MediaPlaybackAutoRepeatMode]::List -or $pb2.IsShuffleActive -eq $false)) {

                        $modeOk = $true

                    }

                }

            }

        } else {

            # repeat-all 列表循环：先关随机，再设置 List

            if ($pb -and $pb.IsShuffleActive -eq $true) {

                $null = Await ($session.TryChangeShuffleActiveAsync($false)) ([bool])

                Start-Sleep -Milliseconds 80

            }

            $res = Await ($session.TryChangeAutoRepeatModeAsync([Windows.Media.MediaPlaybackAutoRepeatMode]::List)) ([bool])

            if ($res -eq $true) {

                $modeOk = $true

            } else {

                Start-Sleep -Milliseconds 100

                $pb2 = $session.GetPlaybackInfo()

                if ($pb2 -and $pb2.AutoRepeatMode -eq [Windows.Media.MediaPlaybackAutoRepeatMode]::List) { $modeOk = $true }

            }

        }

    } catch {

        $modeOk = $false

    }

    return $modeOk

}

while ($true) {

    if (-not (Get-Process -Id $parentPid -ErrorAction SilentlyContinue)) { exit }

    if (-not $mgr) {

        $mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])

    }

    try {

        if (-not $session) {

            $session = Select-BestSmtcSession $mgr

        }

        while ($udp.Available -gt 0) {

            $bytes = $udp.Receive([ref]$ep)

            $cmdStr = [System.Text.Encoding]::UTF8.GetString($bytes)

            if ($cmdStr.StartsWith("lock:")) {

                $global:lockedMediaApp = ($cmdStr.Substring(5)).ToLower().Trim()

                $global:preferredMediaApp = $global:lockedMediaApp

                $session = Select-BestSmtcSession $mgr

            }

            elseif ($cmdStr -eq "unlock") {

                $global:lockedMediaApp = ""

                $session = Select-BestSmtcSession $mgr

            }

            elseif ($cmdStr.StartsWith("select:")) {

                if (-not $global:lockedMediaApp) {

                    $global:preferredMediaApp = ($cmdStr.Substring(7)).ToLower().Trim()

                    $global:lastActiveSmtcApp = $global:preferredMediaApp

                    $session = Select-BestSmtcSession $mgr

                }

            }

            else {

                if (-not $session) { $session = Select-BestSmtcSession $mgr }

                if ($session) {

                    if ($cmdStr -eq "toggle") {

                        $pb = $session.GetPlaybackInfo()

                        $isP = ($pb -and $pb.PlaybackStatus -eq [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus]::Playing)

                        $res = Await ($session.TryTogglePlayPauseAsync()) ([bool])

                        if ($res -ne $true) {

                            if ($isP) { $null = Await ($session.TryPauseAsync()) ([bool]) }

                            else { $null = Await ($session.TryPlayAsync()) ([bool]) }

                        }

                    }

                    elseif ($cmdStr -eq "pause") {

                        $res = Await ($session.TryPauseAsync()) ([bool])

                        if ($res -ne $true) { $null = Await ($session.TryTogglePlayPauseAsync()) ([bool]) }

                    }

                    elseif ($cmdStr -eq "play") {

                        $res = Await ($session.TryPlayAsync()) ([bool])

                        if ($res -ne $true) { $null = Await ($session.TryTogglePlayPauseAsync()) ([bool]) }

                    }

                    elseif ($cmdStr -eq "next") { $null = Await ($session.TrySkipNextAsync()) ([bool]) }

                    elseif ($cmdStr -eq "prev") { $null = Await ($session.TrySkipPreviousAsync()) ([bool]) }

                    elseif ($cmdStr.StartsWith("seek:")) {

                        $ms = [int64]($cmdStr.Substring(5))

                        $ticks = $ms * 10000

                        $null = Await ($session.TryChangePlaybackPositionAsync($ticks)) ([bool])

                        $lastSeekMs = $ms

                        $lastSeekTime = [DateTimeOffset]::UtcNow

                    }

                    elseif ($cmdStr.StartsWith("mode:")) {

                        $targetMode = $cmdStr.Substring(5)

                        $modeOk = Apply-PlayMode $session $targetMode

                        $evt = @{ event = "mode_result"; requested = $targetMode; ok = [bool]$modeOk; app = ("" + $session.SourceAppUserModelId) }

                        Write-Output ($evt | ConvertTo-Json -Compress)

                    }

                }

            }

        }

        $session = Select-BestSmtcSession $mgr
        if (-not $session) {
            $inactiveSess = Get-ActiveSessionsSnapshot
            if (-not $inactiveSess -or $inactiveSess.Count -eq 0) {
                Write-Output '{"active":false,"active_sessions":[]}'
            } else {
                Write-Output (@{ active = $false; active_sessions = $inactiveSess } | ConvertTo-Json -Compress)
            }
        } else {

            $info = $session.GetPlaybackInfo()

            $isPlaying = ($info -and $info.PlaybackStatus -eq [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus]::Playing)

            $remoteMode = "repeat-all"

            if ($info) {

                if ($info.AutoRepeatMode -eq [Windows.Media.MediaPlaybackAutoRepeatMode]::Track) {

                    $remoteMode = "repeat-one"

                } elseif ($info.IsShuffleActive -eq $true) {

                    $remoteMode = "shuffle"

                } elseif ($info.AutoRepeatMode -eq [Windows.Media.MediaPlaybackAutoRepeatMode]::None) {

                    $remoteMode = "sequential"

                } else {

                    $remoteMode = "repeat-all"

                }

            }

            $props = Await ($session.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])

            if ((-not $props -or [string]::IsNullOrWhiteSpace($props.Title)) -and $all -and $all.Count -gt 1) {

                foreach ($altSession in $all) {

                    if ($altSession -and $altSession -ne $session) {

                        try {

                            $altProps = Await ($altSession.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])

                            if ($altProps -and -not [string]::IsNullOrWhiteSpace($altProps.Title)) {

                                $session = $altSession

                                $props = $altProps

                                break

                            }

                        } catch {}

                    }

                }

            }

            if (-not $props -or [string]::IsNullOrWhiteSpace($props.Title)) {
                $inactiveSess = Get-ActiveSessionsSnapshot
                if (-not $inactiveSess -or $inactiveSess.Count -eq 0) {
                    Write-Output '{"active":false,"active_sessions":[]}'
                } else {
                    Write-Output (@{ active = $false; active_sessions = $inactiveSess } | ConvertTo-Json -Compress)
                }
            } else {

                $tl = $session.GetTimelineProperties()

                $durMs = if ($tl) { [int64]$tl.EndTime.TotalMilliseconds } else { 0 }

                $rawPos = if ($tl) { [double]$tl.Position.TotalMilliseconds } else { 0 }

                # 检查是否刚发生过 Seek（1200ms 内）：若 SMTC 真实位置尚未跳到目标附近，优先保持目标进度，防止旧进度回弹

                $curKey = "$($props.Title)__$($props.Artist)"

                if ($curKey -ne $lastTimelineKey -or ($isPlaying -and -not $lastTimelinePlaying)) {
                    $timelineAnchorGuard = [DateTimeOffset]::UtcNow
                }
                $lastTimelineKey = $curKey
                $lastTimelinePlaying = $isPlaying

                $sinceSeekMs = ([DateTimeOffset]::UtcNow - $lastSeekTime).TotalMilliseconds

                if ($lastSeekMs -ge 0 -and $sinceSeekMs -lt 1500) {

                    if ($sinceSeekMs -ge 350 -and $tl -and [Math]::Abs($rawPos - $lastSeekMs) -lt 3000) {

                        # SMTC 已经跳转到位，解除保护

                        $lastSeekMs = -1

                        $posMs = $rawPos

                        if ($rawPos -gt 0 -and $isPlaying -and $tl -and $tl.LastUpdatedTime) {

                            $effTime = if ($tl.LastUpdatedTime -gt $timelineAnchorGuard) { $tl.LastUpdatedTime } else { $timelineAnchorGuard }
                            $elapsed = ([DateTimeOffset]::UtcNow - $effTime).TotalMilliseconds

                            $maxElapsed = if ($durMs -gt 0) { [Math]::Max(60000, $durMs + 5000) } else { 600000 }

                            if ($elapsed -gt 0 -and $elapsed -lt $maxElapsed) { $posMs += $elapsed }

                        }

                    } else {

                        # 仍处于旧位置或处于首帧跳转保护期，保持目标进度 + 播放经过时间

                        $posMs = [double]$lastSeekMs + (if ($isPlaying) { $sinceSeekMs } else { 0 })

                    }

                } else {

                    $lastSeekMs = -1

                    $posMs = $rawPos

                    if ($rawPos -gt 0 -and $isPlaying -and $tl -and $tl.LastUpdatedTime) {

                        $effTime = if ($tl.LastUpdatedTime -gt $timelineAnchorGuard) { $tl.LastUpdatedTime } else { $timelineAnchorGuard }
                        $elapsed = ([DateTimeOffset]::UtcNow - $effTime).TotalMilliseconds

                        $maxElapsed = if ($durMs -gt 0) { [Math]::Max(60000, $durMs + 5000) } else { 600000 }

                        if ($elapsed -gt 0 -and $elapsed -lt $maxElapsed) { $posMs += $elapsed }

                    }

                }

                if ($durMs -gt 0 -and $posMs -gt $durMs) { $posMs = $durMs }

                if ($curKey -ne $lastThumbKey) {

                    $lastThumbKey = $curKey

                    $cachedThumbB64 = ""

                    $lastSentThumbKey = ""

                    $keyFirstSeenAt = [DateTimeOffset]::UtcNow

                }

                # 换歌初期 2.5 秒内允许重新探测 Thumbnail 是否已更新为新曲绘（解决部分播放器如高版本网易云切歌时延后更新 Thumbnail 的问题）

                $allowThumbRecheck = [string]::IsNullOrEmpty($cachedThumbB64) -or (([DateTimeOffset]::UtcNow - $keyFirstSeenAt).TotalMilliseconds -lt 2500)

                if ($allowThumbRecheck -and $props.Thumbnail) {

                    try {

                        $stream = Await ($props.Thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])

                        if ($stream) {

                            $netStream = $asStreamMethod.Invoke($null, @($stream))

                            if ($netStream) {

                                $mem = New-Object System.IO.MemoryStream

                                $netStream.CopyTo($mem)

                                $bytes = $mem.ToArray()

                                if ($bytes -and $bytes.Length -gt 0) {

                                    $mime = "image/jpeg"

                                    if ($bytes.Length -ge 4 -and $bytes[0] -eq 137 -and $bytes[1] -eq 80 -and $bytes[2] -eq 78 -and $bytes[3] -eq 71) {

                                        $mime = "image/png"

                                    }

                                    $newThumbB64 = "data:$mime;base64," + [Convert]::ToBase64String($bytes)

                                    if ($newThumbB64 -ne $cachedThumbB64) {

                                        $cachedThumbB64 = $newThumbB64

                                        $lastSentThumbKey = ""

                                    }

                                }

                                $netStream.Dispose()

                                $mem.Dispose()

                            }

                            $stream.Dispose()

                        }

                    } catch {}

                }

                # 封面数据写入独立临时文件，避免 JSON 行超过 readline 的 64KB 单行限制

                # smtc_cover 字段仅传控制标记: "file"（新封面已写入临时文件）/ "cached"（已发送过）/ ""（无封面）

                $thumbFileTag = ""

                if ($cachedThumbB64 -and $lastSentThumbKey -ne $curKey) {

                    try {

                        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)

                        [System.IO.File]::WriteAllText($thumbTmpFile, $cachedThumbB64, $utf8NoBom)

                        $thumbFileTag = "file"

                        $lastSentThumbKey = $curKey

                    } catch { $thumbFileTag = "" }

                } elseif ($cachedThumbB64 -and $lastSentThumbKey -eq $curKey) {

                    # 封面已成功发送过，告知 Python 直接使用已缓存的值，无需重读文件

                    $thumbFileTag = "cached"

                }

                $hasTimeline = [bool]($tl -and $durMs -gt 0)

                $canSeek = [bool]($info -and $info.Controls -and $info.Controls.IsPlaybackPositionEnabled -eq $true)

                $canPlayPause = $true

                $canPrev = $true

                $canNext = $true

                $canChangeMode = $false

                if ($info -and $info.Controls) {

                    $canPlayPause = [bool]($info.Controls.IsPlayPauseToggleEnabled -eq $true -or $info.Controls.IsPlayEnabled -eq $true -or $info.Controls.IsPauseEnabled -eq $true)

                    $canPrev = [bool]($info.Controls.IsPreviousEnabled -eq $true)

                    $canNext = [bool]($info.Controls.IsNextEnabled -eq $true)

                    if ($info.Controls.IsRepeatEnabled -eq $true -or $info.Controls.IsShuffleEnabled -eq $true) {

                        $canChangeMode = $true

                    }

                }

                $nowUtc = [DateTimeOffset]::UtcNow
                $shouldScanAllSess = (-not $global:cachedActiveSessions) -or ((-not $global:lastActiveSessionsTime) -or ($nowUtc - $global:lastActiveSessionsTime).TotalMilliseconds -gt 2500)
                if ($shouldScanAllSess) {
                    $global:lastActiveSessionsTime = $nowUtc
                    $activeSessions = @()
                    $allSess = $global:allSmtcSessions
                    if (-not $allSess -and $all) { $allSess = $all }
                    if (-not $allSess -and $session) { $allSess = @($session) }
                    if ($allSess) {
                        foreach ($s_item in $allSess) {
                            if ($s_item) {
                                $s_app = ("" + $s_item.SourceAppUserModelId)
                                if (-not [string]::IsNullOrWhiteSpace($s_app)) {
                                    $s_pb = $s_item.GetPlaybackInfo()
                                    $s_isP = ($s_pb -and $s_pb.PlaybackStatus -eq [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionPlaybackStatus]::Playing)
                                    $s_isLocked = ($global:lockedMediaApp -ne "" -and $s_app.ToLower().Contains($global:lockedMediaApp.ToLower()))
                                    $activeSessions += @{
                                        id = $s_app
                                        is_playing = [bool]$s_isP
                                        is_locked = [bool]$s_isLocked
                                    }
                                }
                            }
                        }
                    }
                    $global:cachedActiveSessions = $activeSessions
                } else {
                    $activeSessions = $global:cachedActiveSessions
                }

                $outObj = @{

                    active = $true

                    app = "" + $session.SourceAppUserModelId

                    title = ("" + $props.Title).Trim()

                    artist = ("" + $props.Artist).Trim()

                    album = ("" + $props.AlbumTitle).Trim()

                    is_playing = [bool]$isPlaying

                    remote_mode = $remoteMode

                    position_ms = [int64][Math]::Max(0, $posMs)

                    duration_ms = [int64][Math]::Max(0, $durMs)

                    can_play_pause = $canPlayPause

                    can_previous = $canPrev

                    can_next = $canNext

                    can_seek = $canSeek

                    can_change_mode = $canChangeMode

                    smtc_has_timeline = $hasTimeline

                    smtc_cover = $thumbFileTag

                    locked_media_app = $global:lockedMediaApp

                    active_sessions = $activeSessions

                }

                Write-Output ($outObj | ConvertTo-Json -Compress)

            }

        }

    } catch {

        Write-Output '{"active":false}'

    }

    try {
        if ($udp -and $udp.Client) {
            $null = $udp.Client.Poll(180000, [System.Net.Sockets.SelectMode]::SelectRead)
        } else {
            Start-Sleep -Milliseconds 180
        }
    } catch {
        Start-Sleep -Milliseconds 180
    }

}

"""
OPTIMISTIC_PLAY_STATE = None
OPTIMISTIC_PLAY_UNTIL = 0.0
EMPTY_TICKS_COUNT = 0
CURRENT_ACTIVE_SONG_KEY = ""
CURRENT_CAN_SEEK_LATCH = False
CURRENT_CAN_MODE_LATCH = False
LATEST_SMTC_THUMB_BY_KEY = {}
LYRICS_DB_PATH = os.path.join(APP_DATA_DIR, "lyrics_cache.db")
LYRICS_DB_LOCK = threading.Lock()

def init_lyrics_cache_db():
    try:
        with LYRICS_DB_LOCK:
            conn = sqlite3.connect(LYRICS_DB_PATH, timeout=5)
            cursor = conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("""

                CREATE TABLE IF NOT EXISTS song_cache (

                    cache_key TEXT PRIMARY KEY,

                    song_id INTEGER,

                    matched_duration_ms INTEGER,

                    cover TEXT,

                    yrc TEXT,

                    lrc TEXT,

                    tlyric TEXT,

                    is_podcast INTEGER,

                    is_non_music_app INTEGER,

                    pic_url TEXT,

                    updated_at REAL

                );

            """)
            conn.commit()
            conn.close()

    except Exception as e:
        log_bridge(f"SQLite 缓存数据库初始化异常: {e}")

def get_cached_song_meta(cache_key: str) -> dict:
    if not cache_key:
        return None

    try:
        with LYRICS_DB_LOCK:
            conn = sqlite3.connect(LYRICS_DB_PATH, timeout=3)
            cursor = conn.cursor()
            cursor.execute("""

                SELECT song_id, matched_duration_ms, cover, yrc, lrc, tlyric, is_podcast, is_non_music_app, pic_url

                FROM song_cache WHERE cache_key = ?

            """, (cache_key,))
            row = cursor.fetchone()
            conn.close()

            if row:
                return {
                    "song_id": row[0],
                    "matched_duration_ms": row[1] or 0,
                    "cover": row[2] or "",
                    "yrc": row[3] or "",
                    "lrc": row[4] or "",
                    "tlyric": row[5] or "",
                    "is_podcast": bool(row[6]),
                    "is_non_music_app": bool(row[7]),
                    "pic_url": row[8] or ""

                }

    except Exception as e:
        log_bridge(f"SQLite 读取异常 ({cache_key}): {e}")

    return None

def save_cached_song_meta(cache_key: str, data: dict):
    if not cache_key or not isinstance(data, dict):
        return

    try:
        with LYRICS_DB_LOCK:
            conn = sqlite3.connect(LYRICS_DB_PATH, timeout=3)
            cursor = conn.cursor()
            cursor.execute("""

                INSERT OR REPLACE INTO song_cache

                (cache_key, song_id, matched_duration_ms, cover, yrc, lrc, tlyric, is_podcast, is_non_music_app, pic_url, updated_at)

                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

            """, (
                cache_key,
                data.get("song_id"),
                int(data.get("matched_duration_ms", 0) or 0),
                data.get("cover", "") or "",
                data.get("yrc", "") or "",
                data.get("lrc", "") or "",
                data.get("tlyric", "") or "",
                1 if data.get("is_podcast") else 0,
                1 if data.get("is_non_music_app") else 0,
                data.get("pic_url", "") or "",
                time.time()

            ))
            conn.commit()
            conn.close()

    except Exception as e:
        log_bridge(f"SQLite 写入异常 ({cache_key}): {e}")

def load_recent_song_cache_from_db(limit: int = 500):
    try:
        with LYRICS_DB_LOCK:
            conn = sqlite3.connect(LYRICS_DB_PATH, timeout=3)
            cursor = conn.cursor()
            cursor.execute("""

                SELECT cache_key, song_id, matched_duration_ms, cover, yrc, lrc, tlyric, is_podcast, is_non_music_app, pic_url

                FROM song_cache ORDER BY updated_at DESC LIMIT ?

            """, (limit,))
            rows = cursor.fetchall()
            conn.close()

            for r in rows:
                SONG_CACHE[r[0]] = {
                    "song_id": r[1],
                    "matched_duration_ms": r[2] or 0,
                    "cover": r[3] or "",
                    "yrc": r[4] or "",
                    "lrc": r[5] or "",
                    "tlyric": r[6] or "",
                    "is_podcast": bool(r[7]),
                    "is_non_music_app": bool(r[8]),
                    "pic_url": r[9] or ""

                }

    except Exception as e:
        log_bridge(f"预热本地歌词缓存异常: {e}")

NETEASE_CONN = None
NETEASE_CONN_LOCK = threading.Lock()

def netease_api_request(path: str, params: dict, timeout: float = 3.5) -> dict:
    global NETEASE_CONN
    query = urllib.parse.urlencode(params)
    full_path = f"{path}?{query}"

    with NETEASE_CONN_LOCK:
        for attempt in range(2):
            try:
                if NETEASE_CONN is None:
                    NETEASE_CONN = http.client.HTTPSConnection("music.163.com", timeout=timeout)

                NETEASE_CONN.request("GET", full_path, headers=HEADERS)
                resp = NETEASE_CONN.getresponse()

                if resp.status == 200:
                    raw_body = resp.read().decode("utf-8", errors="ignore")

                    return json.loads(raw_body)

                else:
                    try:
                        NETEASE_CONN.close()

                    except Exception:
                        pass

                    NETEASE_CONN = None

            except Exception:
                if NETEASE_CONN:
                    try:
                        NETEASE_CONN.close()

                    except Exception:
                        pass

                NETEASE_CONN = None

                if attempt == 1:
                    try:
                        req = urllib.request.Request(f"https://music.163.com{full_path}", headers=HEADERS)

                        with urllib.request.urlopen(req, timeout=timeout) as fallback_resp:
                            return json.loads(fallback_resp.read().decode("utf-8", errors="ignore"))

                    except Exception:
                        return {}

    return {}

def is_pseudo_instrumental(text_block: str) -> bool:
    if not text_block: return False
    lines = [line.strip() for line in re.sub(r"\[\d+:\d+(?:\.\d+)?\]", "", text_block).splitlines() if line.strip()]

    if 0 < len(lines) <= 4:
        content = "".join(lines)

        if any(kw in content for kw in ("纯音乐", "请欣赏", "Instrumental", "作词 : 无", "作曲 :", "没有填词", "暂无歌词")):
            return True

    return False

def http_get_json(url: str, params: dict) -> dict:
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{query}", headers=HEADERS)

    with urllib.request.urlopen(req, timeout=4.5) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))

def download_image_as_base64(url: str) -> str:
    if not url:
        return ""

    if url.startswith("data:"):
        return url

    if url.startswith("http://"):
        url = "https://" + url[7:]

    try:
        req = urllib.request.Request(url, headers=HEADERS)

        with urllib.request.urlopen(req, timeout=2.0) as resp:
            raw_bytes = resp.read()

            if raw_bytes and len(raw_bytes) > 200:
                mime = "image/png" if raw_bytes[:4] == b"\x89PNG" else "image/jpeg"

                return f"data:{mime};base64," + base64.b64encode(raw_bytes).decode("ascii")

    except Exception as e:
        log_bridge(f"在线曲绘下载跳过: {e}")

    return ""

def make_song_cache_key(title: str, artist: str, app_id: str = "") -> str:
    return f"{(app_id or '').strip().lower()}__{(title or '').strip().lower()}__{(artist or '').strip().lower()}"

def clean_str_for_match(s: str) -> str:
    return re.sub(r"[\s\(\)\[\]（）【】\-_feat\.ft\.&,、/]", "", (s or "").lower())

def build_podcast_pseudo_lyrics(title: str, artist: str, duration_ms: int) -> tuple:
    dur = max(60000, int(duration_ms or 3600000))
    safe_title = (title or "播客节目").strip()
    safe_artist = (artist or "未知主播").strip()
    yrc = f"[0,{dur}](0,{dur},0){safe_title}"
    lrc = f"[00:00.00]{safe_title}"
    tlyric = f"[00:00.00]{safe_artist}"

    return yrc, lrc, tlyric

def fetch_netease_metadata_sync(title: str, artist: str, album: str, duration_ms: int, app_id: str = "") -> dict:
    cache_key = make_song_cache_key(title, artist, app_id)

    if cache_key in SONG_CACHE:
        return SONG_CACHE[cache_key]

    # 优先查本地持久化 SQLite 缓存（毫秒级命中）
    db_cached = get_cached_song_meta(cache_key)

    if db_cached:
        SONG_CACHE[cache_key] = db_cached

        return db_cached

    res = {
        "song_id": None,
        "matched_duration_ms": 0,
        "cover": "",
        "yrc": "",
        "lrc": "",
        "tlyric": "",
        "is_podcast": False,
        "is_non_music_app": False,
        "pic_url": ""

    }

    if not is_valid_music_app(app_id):
        res["is_non_music_app"] = True
        SONG_CACHE[cache_key] = res
        save_cached_song_meta(cache_key, res)

        return res

    if is_strict_podcast(title, artist, album, app_id):
        res["is_podcast"] = True
        res["cover"] = ""
        res["yrc"], res["lrc"], res["tlyric"] = build_podcast_pseudo_lyrics(title, artist, duration_ms)
        SONG_CACHE[cache_key] = res
        save_cached_song_meta(cache_key, res)

        return res

    try:
        search_kw = f"{title} {artist}".strip()
        data = netease_api_request("/api/cloudsearch/pc", {"s": search_kw, "type": 1, "limit": 10})
        songs = data.get("result", {}).get("songs", [])

        if not songs:
            cleaned_title = re.sub(r"[\(（\[【].*?[\)）\]】]", "", title).strip()

            if cleaned_title and cleaned_title != title:
                data = netease_api_request("/api/cloudsearch/pc", {"s": f"{cleaned_title} {artist}".strip(), "type": 1, "limit": 10})
                songs = data.get("result", {}).get("songs", [])

        if songs:
            scored_candidates = []
            c_title = clean_str_for_match(title)
            c_artist = clean_str_for_match(artist)
            c_album = clean_str_for_match(album)

            for s in songs:
                score = 0
                s_name = clean_str_for_match(s.get("name", ""))
                s_artists_list = [clean_str_for_match(a.get("name", "")) for a in s.get("ar", [])]
                c_s_art = "".join(s_artists_list)
                s_album = clean_str_for_match(s.get("al", {}).get("name", ""))
                s_dur = int(s.get("dt", 0))

                if s_name == c_title:
                    score += 120
                elif c_title and (c_title in s_name or s_name in c_title):
                    score += 60
                else:
                    score -= 80

                if c_artist:
                    if c_artist == c_s_art:
                        score += 120
                    elif c_artist in c_s_art or c_s_art in c_artist:
                        score += 90
                    else:
                        art_parts = [clean_str_for_match(p) for p in re.split(r"[/&,、\s]+", (artist or "").lower()) if len(clean_str_for_match(p)) >= 2]
                        matched_parts = sum(1 for p in art_parts if p in c_s_art)
                        if matched_parts > 0:
                            score += int(85 * (matched_parts / max(1, len(art_parts))))
                        else:
                            score -= 100

                if c_album and s_album:
                    if c_album == s_album:
                        score += 90
                    elif c_album in s_album or s_album in c_album:
                        score += 35

                if duration_ms > 0 and s_dur > 0:
                    diff = abs(duration_ms - s_dur)
                    if diff <= 2500:
                        score += 45
                    elif diff <= 6000:
                        score += 15
                    elif diff > 16000:
                        score -= 75

                scored_candidates.append((score, s))

            scored_candidates.sort(key=lambda x: x[0], reverse=True)
            best_song = None
            chosen_lyric_data = None
            filter_enabled = bool(LATEST_SETTINGS.get("filterPseudoInstrumentalLyrics", True))

            for score, s in scored_candidates:
                if score < 70:
                    break
                s_id = s["id"]
                l_data = netease_api_request("/api/song/lyric", {"id": s_id, "lv": -1, "kv": -1, "tv": -1, "yv": -1})
                raw_yrc = l_data.get("yrc", {}).get("lyric", "")
                raw_lrc = l_data.get("lrc", {}).get("lyric", "")
                raw_tlyric = l_data.get("tlyric", {}).get("lyric", "")
                has_actual_lyrics = bool(raw_lrc or raw_yrc)
                if filter_enabled and (is_pseudo_instrumental(raw_lrc) or is_pseudo_instrumental(raw_yrc)):
                    has_actual_lyrics = False

                if has_actual_lyrics:
                    best_song = s
                    chosen_lyric_data = (raw_yrc, raw_lrc, raw_tlyric, False)
                    break
                elif best_song is None:
                    best_song = s
                    chosen_lyric_data = ("", "", "", True)

            if best_song and chosen_lyric_data:
                song_id = best_song["id"]
                res["song_id"] = song_id
                res["matched_duration_ms"] = int(best_song.get("dt", 0))
                res["pic_url"] = best_song.get("al", {}).get("picUrl", "")
                res["yrc"], res["lrc"], res["tlyric"], res["is_pure_music"] = chosen_lyric_data

    except Exception as e:
        log_bridge(f"在线歌词拉取异常 ({title}): {e}")

    # 极速返回：歌词解析完成后立即返回并缓存，绝不阻滞在高清曲绘下载上
    SONG_CACHE[cache_key] = res
    save_cached_song_meta(cache_key, res)

    return res

async def _async_resolve_and_broadcast_song(raw_state: dict, ck: str):
    global CURRENT_FETCH_TOKEN, LATEST_SMTC_STATE
    CURRENT_FETCH_TOKEN += 1
    req_token = CURRENT_FETCH_TOKEN

    if ck in FETCHING_KEYS:
        return

    FETCHING_KEYS.add(ck)

    try:
        t = raw_state.get("title", "")
        a = raw_state.get("artist", "")
        al = raw_state.get("album", "")
        dur = raw_state.get("duration_ms", 0)
        app_id = raw_state.get("app", "")

        # 阶段 1：毫秒级极速拉取歌词（使用 Keep-Alive 连接与去图片化）
        meta = await asyncio.to_thread(fetch_netease_metadata_sync, t, a, al, dur, app_id)

        if req_token != CURRENT_FETCH_TOKEN:
            return

        is_pod = bool(meta.get("is_podcast", False))
        is_non_music = bool(meta.get("is_non_music_app", False))
        stored_smtc_thumb = LATEST_SMTC_THUMB_BY_KEY.get(ck, "")
        raw_smtc_thumb = raw_state.get("smtc_cover", "") or stored_smtc_thumb

        if is_non_music:
            cover_val, smtc_cover_val = "", ""
            yrc_val, lrc_val, tlyric_val = "", "", ""

        elif is_pod:
            cover_val, smtc_cover_val = "", ""
            yrc_val, lrc_val, tlyric_val = meta.get("yrc", ""), meta.get("lrc", ""), meta.get("tlyric", "")

        else:
            cover_val = meta.get("cover", "")
            smtc_cover_val = raw_smtc_thumb
            yrc_val, lrc_val, tlyric_val = meta.get("yrc", ""), meta.get("lrc", ""), meta.get("tlyric", "")

        raw_state["is_podcast"] = is_pod
        raw_state = compensate_browser_frozen_position(raw_state)
        eff_dur = int(raw_state.get("duration_ms", 0) or 0)

        if eff_dur <= 0 and meta.get("matched_duration_ms", 0) > 0:
            eff_dur = int(meta["matched_duration_ms"])

        app_lower = (raw_state.get("app", "") or "").lower()
        is_non_timeline_app = bool(re.search(r"kugou", app_lower)) or not bool(raw_state.get("smtc_has_timeline", False))
        has_tl = bool(raw_state.get("smtc_has_timeline", False)) and not is_non_timeline_app

        # 阶段 1 立即广播：歌词瞬间送达前端展示！
        LATEST_SMTC_STATE = {
            **raw_state,
            "duration_ms": eff_dur,
            "smtc_cover": smtc_cover_val,
            "cover": cover_val,
            "yrc": yrc_val,
            "lrc": lrc_val,
            "tlyric": tlyric_val,
            "is_podcast": is_pod,
            "is_non_music_app": is_non_music,
            "can_play_pause": bool(raw_state.get("can_play_pause", True)),
            "can_previous": bool(raw_state.get("can_previous", True)),
            "can_next": bool(raw_state.get("can_next", True)),
            "can_seek": False if is_non_timeline_app else CURRENT_CAN_SEEK_LATCH,
            "can_change_mode": CURRENT_CAN_MODE_LATCH,
            "timeline_fallback": True if is_non_timeline_app else (not has_tl),
            "smtc_restarts": RESTART_COUNT

        }
        broadcast_ws_event(LATEST_SMTC_STATE)

        # 阶段 2：在后台异步下载高清曲绘并无感切换
        pic_url = meta.get("pic_url", "")

        if pic_url and not cover_val and not is_pod and not is_non_music:
            try:
                cover_b64 = await asyncio.to_thread(download_image_as_base64, f"{pic_url}?param=600y600")

                if cover_b64 and req_token == CURRENT_FETCH_TOKEN:
                    meta["cover"] = cover_b64
                    SONG_CACHE[ck] = meta
                    save_cached_song_meta(ck, meta)

                    if LATEST_SMTC_STATE.get("active") and LATEST_SMTC_STATE.get("title") == t:
                        LATEST_SMTC_STATE["cover"] = cover_b64
                        broadcast_ws_event(LATEST_SMTC_STATE)

            except Exception as ce:
                log_bridge(f"高清曲绘后台加载跳过: {ce}")

    finally:
        FETCHING_KEYS.discard(ck)

def send_smtc_command(cmd_input):
    global LATEST_SMTC_STATE, OPTIMISTIC_PLAY_STATE, OPTIMISTIC_PLAY_UNTIL, LOCAL_MODE_CMD_LOCK_UNTIL, SEEK_LOCK_UNTIL, SEEK_TARGET_POS

    try:
        data = json.loads(cmd_input) if isinstance(cmd_input, str) else cmd_input

        if not isinstance(data, dict):
            return False

        action = data.get("action", "")

        if action.startswith("host_") and HOST_CMD_HANDLER:
            HOST_CMD_HANDLER(data)

            return True

        cur_play = bool(LATEST_SMTC_STATE.get("is_playing", False))
        is_resuming = (action == "play") or (action == "toggle" and not cur_play)
        if is_resuming and LATEST_SETTINGS.get("audioDeviceLocked"):
            locked_id = LATEST_SETTINGS.get("lockedAudioDeviceId", "")
            if locked_id:
                def _restore_locked_audio_async(_lid=locked_id):
                    try:
                        active_devs = get_audio_output_devices_info(active_only=True)
                        locked_dev = next((d for d in active_devs if d.get("id") == _lid), None)
                        cur_def = next((d for d in active_devs if d.get("is_default")), None)
                        if locked_dev and cur_def and cur_def.get("id") != _lid:
                            log_bridge(f"播放指令恢复媒体，自动拽回锁定的音频输出设备: {locked_dev.get('name')}")
                            set_default_audio_output_device(_lid)
                            broadcast_ws_event({"type": "audio_devices_sync", "audio_devices": get_audio_output_devices_info(active_only=True)})
                    except Exception:
                        pass
                threading.Thread(target=_restore_locked_audio_async, daemon=True).start()

        if action == "toggle":
            send_udp_to_ps("toggle")
            OPTIMISTIC_PLAY_STATE = not cur_play
            OPTIMISTIC_PLAY_UNTIL = time.time() + 1.2
            LATEST_SMTC_STATE["is_playing"] = OPTIMISTIC_PLAY_STATE
            LATEST_SMTC_STATE = compensate_browser_frozen_position(LATEST_SMTC_STATE)
            broadcast_ws_event(LATEST_SMTC_STATE)

        elif action == "pause":
            send_udp_to_ps("pause")
            OPTIMISTIC_PLAY_STATE = False
            OPTIMISTIC_PLAY_UNTIL = time.time() + 1.5
            LATEST_SMTC_STATE["is_playing"] = False
            LATEST_SMTC_STATE = compensate_browser_frozen_position(LATEST_SMTC_STATE)
            broadcast_ws_event(LATEST_SMTC_STATE)

        elif action == "next":
            OPTIMISTIC_PLAY_STATE = True
            OPTIMISTIC_PLAY_UNTIL = time.time() + 1.2
            send_udp_to_ps("next")

        elif action == "prev":
            OPTIMISTIC_PLAY_STATE = True
            OPTIMISTIC_PLAY_UNTIL = time.time() + 1.2
            send_udp_to_ps("prev")

        elif action in ("seek", "scrub"):
            pos_ms = int(data.get("position_ms", 0))
            now_m = time.monotonic()
            SEEK_LOCK_UNTIL = now_m + 3.5
            SEEK_TARGET_POS = pos_ms
            LATEST_SMTC_STATE["position_ms"] = pos_ms
            _BROWSER_TIMELINE_STATE["anchor_pos"] = pos_ms
            _BROWSER_TIMELINE_STATE["anchor_mono"] = now_m
            _BROWSER_TIMELINE_STATE["last_raw_pos"] = pos_ms
            send_udp_to_ps(f"seek:{pos_ms}")
            broadcast_ws_event(LATEST_SMTC_STATE)

        elif action == "mode":
            mode = data.get("mode", "repeat-all")
            LOCAL_MODE_CMD_LOCK_UNTIL = time.time() + 2.5
            LATEST_SETTINGS["playOrderMode"] = mode
            send_udp_to_ps(f"mode:{mode}")
            broadcast_ws_event({"type": "play_mode_sync", "mode": mode})

        elif action in ("lock_media", "lock_media_app"):
            app_to_lock = data.get("app", "") or data.get("appId", "")
            LATEST_SETTINGS["lockedMediaApp"] = app_to_lock
            send_udp_to_ps(f"lock:{app_to_lock}")
            save_current_settings_to_file()
            broadcast_ws_event({"type": "field_sync", "key": "lockedMediaApp", "value": app_to_lock})

        elif action in ("unlock_media", "unlock_media_app"):
            LATEST_SETTINGS["lockedMediaApp"] = ""
            send_udp_to_ps("unlock")
            save_current_settings_to_file()
            broadcast_ws_event({"type": "field_sync", "key": "lockedMediaApp", "value": ""})

        elif action in ("select_media", "switch_media"):
            # 仅在未锁定时允许手动切换当前媒体，绝不篡改已锁定的媒体

            if not LATEST_SETTINGS.get("lockedMediaApp"):
                app_to_sel = data.get("app", "") or data.get("appId", "")

                if app_to_sel:
                    LATEST_SETTINGS["selectedMediaApp"] = app_to_sel
                    save_current_settings_to_file()
                    send_udp_to_ps(f"select:{app_to_sel}")

        return True

    except Exception as e:
        log_bridge(f"处理控制指令异常: {e}")

        return False

def restart_smtc_worker() -> dict:
    global RESTART_COUNT, ACTIVE_PS_PROC
    RESTART_COUNT += 1
    if ACTIVE_PS_PROC:
        try:
            ACTIVE_PS_PROC.kill()
        except Exception:
            pass
    try:
        # 强制终止任何残留的 smtc_bridge_worker powershell 进程
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*smtc_bridge_worker*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
            creationflags=0x08000000, timeout=2.5
        )
    except Exception:
        pass
    broadcast_ws_event({"type": "smtc_restarted", "restarts": RESTART_COUNT})
    return {"ok": True, "restarts": RESTART_COUNT}

async def config_file_watcher_loop():
    global LAST_CONFIG_MTIME, LATEST_SETTINGS, LATEST_OFFSET_MS

    while True:
        try:
            if os.path.exists(CONFIG_FILE):
                mtime = os.path.getmtime(CONFIG_FILE)

                if mtime > LAST_CONFIG_MTIME:
                    LAST_CONFIG_MTIME = mtime

                    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                        cfg = json.load(f)

                    s_dict = cfg.get("settings", cfg)
                    off_ms = cfg.get("lyricOffsetMs", LATEST_OFFSET_MS)

                    if (isinstance(s_dict, dict) and s_dict != LATEST_SETTINGS) or off_ms != LATEST_OFFSET_MS:
                        LATEST_SETTINGS = {**FACTORY_DEFAULT_SETTINGS, **s_dict}
                        LATEST_OFFSET_MS = off_ms
                        broadcast_ws_event({
                            "type": "settings_sync",
                            "system_gpus": SYSTEM_GPUS_DATA,
                            "monitors_info": get_monitors_list(),
                            "system_theme": read_windows_theme_and_accent(),
                            "settings": LATEST_SETTINGS,
                            "lyricOffsetMs": LATEST_OFFSET_MS,
                            "system_fonts": get_installed_system_fonts(),
                            "themeRgb": LATEST_THEME_RGB,
                            "active_preset_name": LATEST_SETTINGS.get("activePresetName", "")
                        })

                        if HOST_CMD_HANDLER:
                            HOST_CMD_HANDLER({"action": "host_apply_child_processes", "settings": LATEST_SETTINGS})

        except Exception:
            pass

        await asyncio.sleep(0.25)

_AUDIO_ANALYZER_REF = None

def force_audio_reconnect():
    try:
        if _AUDIO_ANALYZER_REF is not None and hasattr(_AUDIO_ANALYZER_REF, "ForceReconnect"):
            _AUDIO_ANALYZER_REF.ForceReconnect()
    except Exception:
        pass

async def audio_spectrum_loop():
    """读取 WASAPI Loopback 真实 32 频段音频 FFT 频谱，并向前端广播 native_spectrum 数据"""
    global _AUDIO_ANALYZER_REF
    try:
        import clr
        dll_p = None
        for _ in range(120):
            candidates = [
                os.path.join(APP_DATA_DIR, "ThefenTaskbarScanner_v17.dll"),
                os.path.join(APP_DATA_DIR, "ThefenTaskbarScanner_v16.dll"),
                os.path.join(os.getenv("LOCALAPPDATA", ""), "ThefenMediaPlayer", "ThefenTaskbarScanner_v17.dll"),
                os.path.join(os.getenv("LOCALAPPDATA", ""), "ThefenMediaPlayer", "ThefenTaskbarScanner_v16.dll"),
            ]
            for cp in candidates:
                if cp and os.path.exists(cp):
                    dll_p = cp
                    break
            if dll_p:
                break
            await asyncio.sleep(1.5)
        if not dll_p:
            return
        clr.AddReference(dll_p)
        import ThefenTaskbarScannerNs
        analyzer = getattr(ThefenTaskbarScannerNs, "AudioLoopbackAnalyzer", None)
        if not analyzer:
            return
        _AUDIO_ANALYZER_REF = analyzer
        analyzer.EnsureStarted()
        last_silent_sent = False
        while True:
            await asyncio.sleep(0.035)
            try:
                if not CONNECTED_CLIENTS:
                    continue
                csv_data = str(analyzer.GetLatestSpectrumCsv())
                if csv_data == "SILENT":
                    if not last_silent_sent:
                        last_silent_sent = True
                        broadcast_ws_event({"type": "native_spectrum", "csv": "SILENT"})
                elif csv_data:
                    last_silent_sent = False
                    broadcast_ws_event({"type": "native_spectrum", "csv": csv_data})
            except Exception:
                pass
    except Exception as e:
        log_bridge(f"音频频谱循环初始化异常: {e}")

async def _delay_sync_locked_media_to_ps(app_name: str = ""):
    try:
        locked = LATEST_SETTINGS.get("lockedMediaApp") or app_name
        selected = LATEST_SETTINGS.get("selectedMediaApp")
        if not locked and not selected:
            return
        for delay in [0.8, 1.2, 1.8]:
            await asyncio.sleep(delay)
            if locked:
                send_udp_to_ps(f"lock:{locked}")
            elif selected:
                send_udp_to_ps(f"select:{selected}")
        if locked:
            log_bridge(f"已成功恢复记忆的锁定媒体至 SMTC Worker: {locked}")
        elif selected:
            log_bridge(f"已成功恢复记忆的选中媒体至 SMTC Worker: {selected}")
    except Exception as e:
        log_bridge(f"恢复锁定/选中媒体异常: {e}")

async def smtc_powershell_loop():
    global LATEST_SMTC_STATE, ACTIVE_PS_PROC, OPTIMISTIC_PLAY_STATE
    global EMPTY_TICKS_COUNT, CURRENT_ACTIVE_SONG_KEY, CURRENT_CAN_SEEK_LATCH, CURRENT_CAN_MODE_LATCH
    global LAST_KNOWN_REMOTE_MODE
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE

    while True:
        try:
            # 拼接封面临时文件路径；PowerShell 中正斜杠与反斜杠均有效
            ps_thumb_file = os.path.join(APP_DATA_DIR, 'smtc_thumb_tmp.b64')
            init_locked_app = (LATEST_SETTINGS.get("lockedMediaApp") or "").replace('"', '`"').strip()
            ps_script = (PS_SMTC_SCRIPT_TEMPLATE
                .replace('__UDP_PORT__', str(UDP_CTRL_PORT))
                .replace('__PARENT_PID__', str(PARENT_PID))
                .replace('__THUMB_TMP_FILE__', ps_thumb_file)
                .replace('__INIT_LOCKED_MEDIA__', init_locked_app))

            ps_worker_file = os.path.join(APP_DATA_DIR, "smtc_bridge_worker.ps1")

            try:
                with open(ps_worker_file, "w", encoding="utf-8") as ps_f:
                    ps_f.write(ps_script)

            except Exception:
                pass

            # 使用 4 MB StreamReader 上限，避免 Base64 封面等大块数据触发默认 64KB 限制
            ps_reader_limit = 4 * 1024 * 1024
            proc = await asyncio.create_subprocess_exec(
                "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", ps_worker_file,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                startupinfo=startupinfo, creationflags=0x08000000,
                limit=ps_reader_limit

            )
            ACTIVE_PS_PROC = proc

            if LATEST_SETTINGS.get("lockedMediaApp") or LATEST_SETTINGS.get("selectedMediaApp"):
                asyncio.create_task(_delay_sync_locked_media_to_ps(LATEST_SETTINGS.get("lockedMediaApp", "")))

            while True:
                line = await proc.stdout.readline()

                if not line:
                    break

                text = line.decode("utf-8", errors="ignore").strip()

                if not text.startswith("{"):
                    continue

                try:
                    raw = json.loads(text)

                    # 模式切换结果回调

                    if raw.get("event") == "mode_result":
                        req_mode = raw.get("requested")
                        ok = bool(raw.get("ok"))
                        app_key = raw.get("app", "")

                        if not ok:
                            # 只有真正切换失败了，才通知前端该应用不支持
                            broadcast_ws_event({
                                "type": "mode_failed",
                                "targetMode": req_mode,
                                "message": "当前音乐软件不支持外部切换播放模式"

                            })

                        continue

                    # 退出音乐程序防抖与暂停保活处理
                    if not raw.get("active"):
                        raw_sessions = raw.get("active_sessions")
                        if isinstance(raw_sessions, list) and raw_sessions != LATEST_SMTC_STATE.get("active_sessions"):
                            LATEST_SMTC_STATE["active_sessions"] = raw_sessions
                            if not LATEST_SMTC_STATE.get("active"):
                                broadcast_ws_event(LATEST_SMTC_STATE)
                            else:
                                broadcast_ws_event({"type": "sessions_sync", "active_sessions": raw_sessions})

                        EMPTY_TICKS_COUNT += 1
                        # 若当前处于 Seek 保护期内，坚决忽略任何 active:false 抖动，不改写播放状态也不清除曲目
                        if time.monotonic() < SEEK_LOCK_UNTIL:
                            continue

                        # 避免切歌、缓冲或拖动时间线瞬间 SMTC 属性短暂空缺导致界面闪变“等待音乐播放...”
                        # 仅在连续空缺超过 5 个 tick (约 1 秒) 后才置为暂停保活，绝不能瞬间清空导致媒体丢失
                        if LATEST_SMTC_STATE.get("active") and LATEST_SMTC_STATE.get("is_playing"):
                            if EMPTY_TICKS_COUNT >= 5:
                                LATEST_SMTC_STATE["is_playing"] = False
                                LATEST_SMTC_STATE = compensate_browser_frozen_position(LATEST_SMTC_STATE)
                                broadcast_ws_event(LATEST_SMTC_STATE)

                        # 持续至少 5 个 tick (约 1 秒无任何媒体会话)
                        # 并且：检测音乐软件主进程是否真正退出！若音乐软件（如 cloudmusic.exe 等）已退出，立即置为空闲状态返回等待页面！
                        if EMPTY_TICKS_COUNT >= 5 and (time.monotonic() > SEEK_LOCK_UNTIL):
                            if LATEST_SMTC_STATE.get("active"):
                                last_app_id = (LATEST_SMTC_STATE.get("app") or LATEST_SETTINGS.get("lockedMediaApp") or "").lower()
                                if not is_music_process_running(last_app_id):
                                    reset_browser_timeline()
                                    CURRENT_ACTIVE_SONG_KEY = ""
                                    CURRENT_CAN_SEEK_LATCH = False
                                    LAST_KNOWN_REMOTE_MODE = None
                                    LATEST_SMTC_STATE = dict(EMPTY_IDLE_STATE)
                                    if isinstance(raw_sessions, list):
                                        LATEST_SMTC_STATE["active_sessions"] = raw_sessions
                                    broadcast_ws_event(LATEST_SMTC_STATE)
                        continue

                    EMPTY_TICKS_COUNT = 0
                    now_ts = time.time()
                    t = raw.get("title", "")
                    a = raw.get("artist", "")
                    app_id = raw.get("app", "")
                    ck = make_song_cache_key(t, a, app_id)
                    thumb_tag = raw.get("smtc_cover", "")

                    # smtc_cover 现在是控制标记: "file" / "cached" / ""

                    if thumb_tag == "file":
                        # PS 已将新封面写入临时文件，读取它

                        try:
                            ps_thumb_tmp = os.path.join(APP_DATA_DIR, "smtc_thumb_tmp.b64")

                            with open(ps_thumb_tmp, "r", encoding="utf-8-sig") as _tf:
                                raw_thumb = _tf.read().strip().lstrip('﻿')

                            if raw_thumb:
                                LATEST_SMTC_THUMB_BY_KEY[ck] = raw_thumb

                        except Exception:
                            raw_thumb = LATEST_SMTC_THUMB_BY_KEY.get(ck, "")

                    elif thumb_tag == "cached":
                        # 封面已在上一次 "file" 时缓存，直接取缓存
                        raw_thumb = LATEST_SMTC_THUMB_BY_KEY.get(ck, "")

                    else:
                        raw_thumb = ""

                    smtc_cover_val = raw_thumb or LATEST_SMTC_THUMB_BY_KEY.get(ck, "")
                    raw["smtc_cover"] = smtc_cover_val
                    can_change = bool(raw.get("can_change_mode", False))

                    # 检测是否为不支持外部真实时间轴/Seek的播放器（网易云、酷狗等）
                    app_lower = (app_id or "").lower()
                    is_non_timeline_app = bool(re.search(r"kugou", app_lower)) or not bool(raw.get("smtc_has_timeline", False))

                    # 记忆应用对播放模式切换的支持（避免单曲切换或短暂轮询抖动被误判为不支持）

                    if app_id:
                        if can_change:
                            APP_MODE_SUPPORT_MAP[app_id] = True

                        elif APP_MODE_SUPPORT_MAP.get(app_id):
                            can_change = True

                    # 单曲周期防抖

                    if ck != CURRENT_ACTIVE_SONG_KEY:
                        CURRENT_ACTIVE_SONG_KEY = ck
                        CURRENT_CAN_SEEK_LATCH = False if is_non_timeline_app else bool(raw.get("can_seek", False))
                        CURRENT_CAN_MODE_LATCH = can_change

                    else:
                        if raw.get("can_seek") and not is_non_timeline_app:
                            CURRENT_CAN_SEEK_LATCH = True

                        if can_change:
                            CURRENT_CAN_MODE_LATCH = True

                    if is_non_timeline_app:
                        raw["can_seek"] = False
                        raw["smtc_has_timeline"] = False

                    else:
                        raw["can_seek"] = CURRENT_CAN_SEEK_LATCH

                    raw["can_change_mode"] = CURRENT_CAN_MODE_LATCH

                    # 客户端切歌顺序时，同步到播放器，在命令等待期绝不拽回旧状态
                    remote_m = raw.get("remote_mode")

                    if now_ts < LOCAL_MODE_CMD_LOCK_UNTIL:
                        raw["remote_mode"] = LATEST_SETTINGS.get("playOrderMode", remote_m)

                    elif remote_m:
                        if remote_m != LAST_KNOWN_REMOTE_MODE or LATEST_SETTINGS.get("playOrderMode") != remote_m:
                            LAST_KNOWN_REMOTE_MODE = remote_m
                            LATEST_SETTINGS["playOrderMode"] = remote_m
                            broadcast_ws_event({"type": "play_mode_sync", "mode": remote_m})

                    if OPTIMISTIC_PLAY_STATE is not None:
                        if now_ts < OPTIMISTIC_PLAY_UNTIL:
                            raw["is_playing"] = OPTIMISTIC_PLAY_STATE

                        else:
                            OPTIMISTIC_PLAY_STATE = None

                    cached = SONG_CACHE.get(ck)

                    if cached is None:
                        db_cached = get_cached_song_meta(ck)

                        if db_cached:
                            cached = db_cached
                            SONG_CACHE[ck] = db_cached

                    if cached is None:
                        if ck not in FETCHING_KEYS:
                            # 换新歌且未命中缓存时：先快速尝试在 300ms 内直接完成歌词解析，避免首次广播空歌词闪烁
                            task = asyncio.create_task(_async_resolve_and_broadcast_song(raw, ck))

                            try:
                                await asyncio.wait_for(asyncio.shield(task), timeout=0.3)

                            except asyncio.TimeoutError:
                                pass

                        cached = SONG_CACHE.get(ck)

                        if cached is None:
                            # 300ms 内网络未完成，先广播初始信息（含 SMTC 曲绘与标题），保证 UI 及时响应
                            has_tl = bool(raw.get("smtc_has_timeline", False)) and not is_non_timeline_app
                            init_state = {
                                **raw,
                                "smtc_cover": smtc_cover_val,
                                "cover": "", # 在云端或真实曲绘未解析完成前，cover 保持为空，避免误锁
                                "yrc": "",
                                "lrc": "",
                                "tlyric": "",
                                "is_podcast": False,
                                "is_non_music_app": False,
                                "can_seek": False if is_non_timeline_app else CURRENT_CAN_SEEK_LATCH,
                                "can_change_mode": CURRENT_CAN_MODE_LATCH,
                                "timeline_fallback": True if is_non_timeline_app else (not has_tl),
                                "smtc_restarts": RESTART_COUNT

                            }
                            init_state = compensate_browser_frozen_position(init_state)
                            LATEST_SMTC_STATE = init_state
                            broadcast_ws_event(LATEST_SMTC_STATE)
                            continue

                    is_pod = bool(cached.get("is_podcast", False))
                    is_non_music = bool(cached.get("is_non_music_app", False))

                    if is_non_music:
                        cover_val, smtc_cover_val = "", ""
                        yrc_val, lrc_val, tlyric_val = "", "", ""

                    elif is_pod:
                        cover_val, smtc_cover_val = "", ""
                        yrc_val, lrc_val, tlyric_val = cached["yrc"], cached["lrc"], cached["tlyric"]

                    else:
                        cover_val = cached.get("cover", "") or smtc_cover_val
                        yrc_val, lrc_val, tlyric_val = cached["yrc"], cached["lrc"], cached["tlyric"]

                    raw["is_podcast"] = is_pod
                    raw = compensate_browser_frozen_position(raw)
                    eff_dur = int(raw.get("duration_ms", 0) or 0)

                    if eff_dur <= 0 and cached.get("matched_duration_ms", 0) > 0:
                        eff_dur = int(cached["matched_duration_ms"])

                    has_tl = bool(raw.get("smtc_has_timeline", False)) and not is_non_timeline_app
                    LATEST_SMTC_STATE = {
                        **raw,
                        "duration_ms": eff_dur,
                        "smtc_cover": smtc_cover_val,
                        "cover": cover_val,
                        "yrc": yrc_val,
                        "lrc": lrc_val,
                        "tlyric": tlyric_val,
                        "is_podcast": is_pod,
                        "is_non_music_app": is_non_music,
                        "can_play_pause": bool(raw.get("can_play_pause", True)),
                        "can_previous": bool(raw.get("can_previous", True)),
                        "can_next": bool(raw.get("can_next", True)),
                        "can_seek": False if is_non_timeline_app else CURRENT_CAN_SEEK_LATCH,
                        "can_change_mode": CURRENT_CAN_MODE_LATCH,
                        "timeline_fallback": True if is_non_timeline_app else (not has_tl),
                        "smtc_restarts": RESTART_COUNT

                    }
                    broadcast_ws_event(LATEST_SMTC_STATE)

                except Exception as loop_e:
                    log_bridge(f"解析数据包异常: {loop_e}")

        except Exception as e:
            log_bridge(f"SMTC 子进程异常: {e}")

        await asyncio.sleep(1.2)

# ================= RFC 6455 全双工 WebSocket 总线 =================
WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

def encode_ws_frame(text: str) -> bytes:
    payload = text.encode("utf-8")
    n = len(payload)

    if n < 126:
        header = bytes([0x81, n])

    elif n < 65536:
        header = b"\x81\x7e" + struct.pack(">H", n)

    else:
        header = b"\x81\x7f" + struct.pack(">Q", n)

    return header + payload

async def decode_ws_frame(reader: asyncio.StreamReader):
    while True:
        try:
            b = await reader.readexactly(2)

        except Exception:
            return None

        opcode = b[0] & 0x0F

        if opcode == 0x8:
            return None

        masked = (b[1] >> 7) & 1
        payload_len = b[1] & 0x7F

        if payload_len == 126:
            payload_len = struct.unpack(">H", await reader.readexactly(2))[0]

        elif payload_len == 127:
            payload_len = struct.unpack(">Q", await reader.readexactly(8))[0]

        mask_key = await reader.readexactly(4) if masked else None
        raw_payload = await reader.readexactly(payload_len)

        if opcode in (0x9, 0xA):
            continue

        if masked and mask_key:
            unmasked = bytearray(len(raw_payload))

            for i in range(len(raw_payload)):
                unmasked[i] = raw_payload[i] ^ mask_key[i % 4]

            return unmasked.decode("utf-8", errors="ignore")

        return raw_payload.decode("utf-8", errors="ignore")

def _do_broadcast_in_loop(frame: bytes, exclude_writer=None):
    dead = set()

    for w in list(CONNECTED_CLIENTS):
        if w is exclude_writer:
            continue

        try:
            w.write(frame)

        except Exception:
            dead.add(w)

    for d in dead:
        CONNECTED_CLIENTS.discard(d)

_LAST_DISK_SMTC_WRITE = 0
_LAST_DISK_SMTC_KEY = ""

def broadcast_ws_event(data: dict, exclude_writer=None):
    global _LAST_DISK_SMTC_WRITE, _LAST_DISK_SMTC_KEY

    if isinstance(data, dict) and data.get("active") is not None:
        try: DAILY_TRACKER.on_tick(data)

        except Exception: pass
        now_t = time.time()
        track_key = f"{data.get('title')}__{data.get('artist')}__{data.get('is_playing')}__{data.get('active')}"
        if track_key != _LAST_DISK_SMTC_KEY or (now_t - _LAST_DISK_SMTC_WRITE) >= 3.0:
            _LAST_DISK_SMTC_KEY = track_key
            _LAST_DISK_SMTC_WRITE = now_t
            try:
                p = os.path.join(APP_DATA_DIR, "latest_smtc_state.json")
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False)
            except Exception: pass

    if not CONNECTED_CLIENTS:
        return

    frame = encode_ws_frame(json.dumps(data, ensure_ascii=False))

    if BRIDGE_EVENT_LOOP and BRIDGE_EVENT_LOOP.is_running():
        BRIDGE_EVENT_LOOP.call_soon_threadsafe(_do_broadcast_in_loop, frame, exclude_writer)

    else:
        _do_broadcast_in_loop(frame, exclude_writer)

# ================= Windows CoreAudio 系统主音量控制接口 =================
import ctypes
from ctypes import wintypes
import uuid
CLSCTX_ALL = 23
CLSCTX_INPROC_SERVER = 1

class GUID_VOL(ctypes.Structure):
    _fields_ = [
        ('Data1', wintypes.DWORD),
        ('Data2', wintypes.WORD),
        ('Data3', wintypes.WORD),
        ('Data4', ctypes.c_byte * 8)

    ]

    def __init__(self, s=None):
        super().__init__()

        if s:
            u = uuid.UUID(s)
            self.Data1 = u.time_low
            self.Data2 = u.time_mid
            self.Data3 = u.time_hi_version
            self.Data4 = (ctypes.c_byte * 8)(*u.bytes[8:])

CLSID_MMDeviceEnumerator_VOL = GUID_VOL('{BCDE0395-E52F-467C-8E3D-C4579291692E}')
IID_IMMDeviceEnumerator_VOL = GUID_VOL('{A95664D2-9614-4F35-A746-DE8DB63617E6}')
IID_IAudioEndpointVolume_VOL = GUID_VOL('{5CDF2C82-841E-4546-9722-0CF74078229A}')

def get_system_master_volume_and_mute() -> tuple[float, bool]:
    endpointVolume = None
    defaultDevice = None
    deviceEnumerator = None

    try:
        ctypes.windll.ole32.CoInitialize(None)
        deviceEnumerator = ctypes.c_void_p()
        hr = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(CLSID_MMDeviceEnumerator_VOL),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_IMMDeviceEnumerator_VOL),
            ctypes.byref(deviceEnumerator)

        )

        if hr != 0 or not deviceEnumerator:
            return 0.5, False

        vtbl_enum = ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        GetDefaultAudioEndpoint_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)

        )
        defaultDevice = ctypes.c_void_p()
        hr = GetDefaultAudioEndpoint_proto(vtbl_enum[4])(deviceEnumerator, 0, 1, ctypes.byref(defaultDevice))

        if hr != 0 or not defaultDevice:
            return 0.5, False

        vtbl_device = ctypes.cast(defaultDevice, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        Activate_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID_VOL), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)

        )
        endpointVolume = ctypes.c_void_p()
        hr = Activate_proto(vtbl_device[3])(defaultDevice, ctypes.byref(IID_IAudioEndpointVolume_VOL), CLSCTX_ALL, None, ctypes.byref(endpointVolume))

        if hr != 0 or not endpointVolume:
            return 0.5, False

        vtbl_vol = ctypes.cast(endpointVolume, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        GetMasterVolumeLevelScalar_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))
        cur_vol = ctypes.c_float()
        hr = GetMasterVolumeLevelScalar_proto(vtbl_vol[9])(endpointVolume, ctypes.byref(cur_vol))
        cur_mute = wintypes.BOOL()
        ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vtbl_vol[15])(endpointVolume, ctypes.byref(cur_mute))
        vol_val = float(cur_vol.value) if hr == 0 else 0.5
        mute_val = bool(cur_mute.value)

        return vol_val, mute_val

    except Exception:
        pass

    finally:
        try:
            Release_proto = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)

            if endpointVolume:
                Release_proto(ctypes.cast(endpointVolume, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(endpointVolume)

            if defaultDevice:
                Release_proto(ctypes.cast(defaultDevice, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(defaultDevice)

            if deviceEnumerator:
                Release_proto(ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(deviceEnumerator)

            ctypes.windll.ole32.CoUninitialize()

        except Exception:
            pass

    return 0.5, False

def get_system_master_volume() -> float:
    return get_system_master_volume_and_mute()[0]

def set_system_master_volume(level: float, mute: bool = None) -> bool:
    endpointVolume = None
    defaultDevice = None
    deviceEnumerator = None

    try:
        level = max(0.0, min(1.0, float(level)))
        ctypes.windll.ole32.CoInitialize(None)
        deviceEnumerator = ctypes.c_void_p()
        hr = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(CLSID_MMDeviceEnumerator_VOL),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_IMMDeviceEnumerator_VOL),
            ctypes.byref(deviceEnumerator)

        )

        if hr != 0 or not deviceEnumerator:
            return False

        vtbl_enum = ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        GetDefaultAudioEndpoint_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)

        )
        defaultDevice = ctypes.c_void_p()
        hr = GetDefaultAudioEndpoint_proto(vtbl_enum[4])(deviceEnumerator, 0, 1, ctypes.byref(defaultDevice))

        if hr != 0 or not defaultDevice:
            return False

        vtbl_device = ctypes.cast(defaultDevice, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        Activate_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID_VOL), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)

        )
        endpointVolume = ctypes.c_void_p()
        hr = Activate_proto(vtbl_device[3])(defaultDevice, ctypes.byref(IID_IAudioEndpointVolume_VOL), CLSCTX_ALL, None, ctypes.byref(endpointVolume))

        if hr != 0 or not endpointVolume:
            return False

        vtbl_vol = ctypes.cast(endpointVolume, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        SetMasterVolumeLevelScalar_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p)
        hr = SetMasterVolumeLevelScalar_proto(vtbl_vol[7])(endpointVolume, ctypes.c_float(level), None)
        SetMute_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p)

        if mute is not None:
            SetMute_proto(vtbl_vol[14])(endpointVolume, int(bool(mute)), None)

        elif level > 0.005:
            SetMute_proto(vtbl_vol[14])(endpointVolume, 0, None)

        elif level <= 0.005:
            SetMute_proto(vtbl_vol[14])(endpointVolume, 1, None)

        return (hr == 0)

    except Exception:
        pass

    finally:
        try:
            Release_proto = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)

            if endpointVolume:
                Release_proto(ctypes.cast(endpointVolume, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(endpointVolume)

            if defaultDevice:
                Release_proto(ctypes.cast(defaultDevice, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(defaultDevice)

            if deviceEnumerator:
                Release_proto(ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])(deviceEnumerator)

            ctypes.windll.ole32.CoUninitialize()

        except Exception:
            pass

    return False

CLSID_PolicyConfigClient_VOL = GUID_VOL('{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}')
IID_IPolicyConfig_VOL = GUID_VOL('{F8679F50-850A-41CF-9C72-430F290290C8}')
IID_IPolicyConfigVista_VOL = GUID_VOL('{568B9108-44BF-40B4-9006-86AFE5B5A620}')

class PROPERTYKEY_AUDIO(ctypes.Structure):
    _fields_ = [("fmtid", GUID_VOL), ("pid", wintypes.DWORD)]

class BLOB_AUDIO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.ULONG), ("pBlobData", ctypes.POINTER(ctypes.c_ubyte))]

class PROPVARIANT_UNION_AUDIO(ctypes.Union):
    _fields_ = [
        ("lVal", wintypes.LONG),
        ("ulVal", wintypes.ULONG),
        ("iVal", wintypes.SHORT),
        ("uiVal", wintypes.USHORT),
        ("boolVal", wintypes.SHORT),
        ("pwszVal", wintypes.LPWSTR),
        ("puuid", ctypes.POINTER(GUID_VOL)),
        ("blob", BLOB_AUDIO),

    ]

class PROPVARIANT_AUDIO(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("wReserved1", wintypes.WORD),
        ("wReserved2", wintypes.WORD),
        ("wReserved3", wintypes.WORD),
        ("val", PROPVARIANT_UNION_AUDIO),

    ]

class WAVEFORMATEX_AUDIO(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),

    ]

class WAVEFORMATEXTENSIBLE_AUDIO(ctypes.Structure):
    _fields_ = [
        ("Format", WAVEFORMATEX_AUDIO),
        ("wValidBitsPerSample", wintypes.WORD),
        ("dwChannelMask", wintypes.DWORD),
        ("SubFormat", GUID_VOL),

    ]

_FORM_FACTOR_NAMES = {
    0: "远程网络音频 (RemoteNetworkDevice)",
    1: "扬声器 (Speakers)",
    2: "线路电平 (LineLevel)",
    3: "耳机 (Headphones)",
    4: "麦克风 (Microphone)",
    5: "耳麦 (Headset)",
    6: "听筒 (Handset)",
    7: "数字直通 (DigitalPassthrough)",
    8: "SPDIF 数字光纤/同轴 (SPDIF)",
    9: "HDMI / DisplayPort 数字音频",
    10: "通用音频端点 (UnknownFormFactor)",

}
_DEVICE_STATE_NAMES = {
    1: "启用中 (Active)",
    2: "已禁用 (Disabled)",
    4: "未连接 (Not Present)",
    8: "未插入 (Unplugged)",

}
_CHANNEL_MASK_NAMES = {
    0x1: "单声道 (Mono)",
    0x3: "立体声 (2.0 L/R)",
    0x7: "3.0 声道 (L/R/C)",
    0xB: "2.1 声道 (L/R/LFE)",
    0x33: "四声道环绕 (Quad)",
    0x3F: "5.1 环绕声 (后置)",
    0x60F: "5.1 环绕声 (侧置)",
    0x63F: "7.1 环绕声",

}
_CACHED_AUDIO_DEVICES = []

def _guid_vol_to_str(g: GUID_VOL) -> str:
    try:
        b4 = bytes((x & 0xFF) for x in g.Data4)

        return f"{{{g.Data1:08x}-{g.Data2:04x}-{g.Data3:04x}-{b4[:2].hex()}-{b4[2:].hex()}}}"

    except Exception:
        return ""

def _com_release_safe(ptr):
    if ptr:
        try:
            Release_proto = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
            vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            Release_proto(vtbl[2])(ptr)

        except Exception:
            pass

def _get_default_endpoint_id_for_role(deviceEnumerator, vtbl_enum, role: int) -> str:
    dev = ctypes.c_void_p()
    dev_id_ptr = wintypes.LPWSTR()

    try:
        GetDefaultAudioEndpoint_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)

        )
        hr = GetDefaultAudioEndpoint_proto(vtbl_enum[4])(deviceEnumerator, 0, int(role), ctypes.byref(dev))

        if hr != 0 or not dev:
            return ""

        vtbl_dev = ctypes.cast(dev, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        GetId_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR))

        if GetId_proto(vtbl_dev[5])(dev, ctypes.byref(dev_id_ptr)) == 0 and dev_id_ptr:
            return str(dev_id_ptr.value or "")

    except Exception:
        pass

    finally:
        if dev_id_ptr:
            try:
                ctypes.windll.ole32.CoTaskMemFree(dev_id_ptr)

            except Exception:
                pass

        _com_release_safe(dev)

    return ""

def _get_quick_audio_topology_signature() -> str:
    """轻量级检测当前默认输出设备 ID 与活动输出设备数量（耗时 <0.5ms），用于实时监听系统音频设备切换"""
    deviceEnumerator = ctypes.c_void_p()
    collection = ctypes.c_void_p()

    try:
        ctypes.windll.ole32.CoInitialize(None)
        hr = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(CLSID_MMDeviceEnumerator_VOL),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_IMMDeviceEnumerator_VOL),
            ctypes.byref(deviceEnumerator)

        )

        if hr != 0 or not deviceEnumerator:
            return ""

        vtbl_enum = ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        def_console = _get_default_endpoint_id_for_role(deviceEnumerator, vtbl_enum, 0)
        def_multi = _get_default_endpoint_id_for_role(deviceEnumerator, vtbl_enum, 1)
        def_comms = _get_default_endpoint_id_for_role(deviceEnumerator, vtbl_enum, 2)
        EnumAudioEndpoints_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)

        )
        act_count = wintypes.UINT(0)

        if EnumAudioEndpoints_proto(vtbl_enum[3])(deviceEnumerator, 0, 0x01, ctypes.byref(collection)) == 0 and collection:
            vtbl_col = ctypes.cast(collection, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            GetCount_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT))
            GetCount_proto(vtbl_col[3])(collection, ctypes.byref(act_count))

        return f"{def_console}|{def_multi}|{def_comms}|{act_count.value}"

    except Exception:
        return ""

    finally:
        _com_release_safe(collection)
        _com_release_safe(deviceEnumerator)

        try:
            ctypes.windll.ole32.CoUninitialize()

        except Exception:
            pass

def get_audio_output_devices_info(active_only: bool = True) -> list:
    """获取当前电脑所有音频输出设备的完整信息（含活动、未插入、已禁用、未连接设备及全部硬件属性/采样格式/音量详情）"""
    global _CACHED_AUDIO_DEVICES
    deviceEnumerator = ctypes.c_void_p()
    collection = ctypes.c_void_p()
    devices_result = []

    try:
        ctypes.windll.ole32.CoInitialize(None)
        hr = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(CLSID_MMDeviceEnumerator_VOL),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_IMMDeviceEnumerator_VOL),
            ctypes.byref(deviceEnumerator)

        )

        if hr != 0 or not deviceEnumerator:
            return _CACHED_AUDIO_DEVICES if not active_only else [d for d in _CACHED_AUDIO_DEVICES if d.get("is_active")]

        vtbl_enum = ctypes.cast(deviceEnumerator, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        def_console = _get_default_endpoint_id_for_role(deviceEnumerator, vtbl_enum, 0)
        def_multimedia = _get_default_endpoint_id_for_role(deviceEnumerator, vtbl_enum, 1)
        def_comms = _get_default_endpoint_id_for_role(deviceEnumerator, vtbl_enum, 2)
        state_mask = 0x01 if active_only else 0x0F  # DEVICE_STATEMASK_ALL = 0x0F
        EnumAudioEndpoints_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)

        )
        hr = EnumAudioEndpoints_proto(vtbl_enum[3])(deviceEnumerator, 0, state_mask, ctypes.byref(collection))

        if hr != 0 or not collection:
            return []

        vtbl_col = ctypes.cast(collection, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        GetCount_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT))
        Item_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))
        count = wintypes.UINT(0)
        GetCount_proto(vtbl_col[3])(collection, ctypes.byref(count))
        GetId_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR))
        GetState_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))
        OpenPropertyStore_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))
        Activate_proto = ctypes.WINFUNCTYPE(
            wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID_VOL), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)

        )

        for idx in range(count.value):
            dev = ctypes.c_void_p()
            prop_store = ctypes.c_void_p()
            ep_vol = ctypes.c_void_p()
            dev_id_ptr = wintypes.LPWSTR()

            try:
                if Item_proto(vtbl_col[4])(collection, idx, ctypes.byref(dev)) != 0 or not dev:
                    continue

                vtbl_dev = ctypes.cast(dev, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                dev_id = ""

                if GetId_proto(vtbl_dev[5])(dev, ctypes.byref(dev_id_ptr)) == 0 and dev_id_ptr:
                    dev_id = str(dev_id_ptr.value or "")

                state_val = wintypes.DWORD(0)
                GetState_proto(vtbl_dev[6])(dev, ctypes.byref(state_val))
                st_code = int(state_val.value)
                is_active = (st_code == 1)

                # 严格过滤：若要求只获取活跃设备，非 ACTIVE 状态（未连接、已禁用、未插入等幽灵设备）直接跳过

                if active_only and (st_code != 1 or not is_active):
                    continue

                is_def_console = bool(dev_id and dev_id == def_console)
                is_def_multi = bool(dev_id and dev_id == def_multimedia)
                is_def_comms = bool(dev_id and dev_id == def_comms)
                is_default = bool(is_def_multi or is_def_console)
                default_roles = []

                if is_def_console:
                    default_roles.append("控制台 (Console)")

                if is_def_multi:
                    default_roles.append("多媒体 (Multimedia)")

                if is_def_comms:
                    default_roles.append("通信 (Communications)")

                friendly_name = ""
                endpoint_desc = ""
                adapter_name = ""
                enumerator_name = ""
                hardware_id = ""
                instance_id = ""
                container_id = ""
                driver_inf = ""
                driver_section = ""
                driver_date = ""
                driver_version = ""
                driver_provider = ""
                endpoint_guid = ""
                jack_subtype = ""
                form_factor = 10
                supports_event_driven = None
                sample_rate_hz = 0
                bit_depth = 0
                valid_bits = 0
                channels = 0
                channel_mask = 0
                avg_bytes_per_sec = 0
                block_align = 0
                format_tag = 0
                subformat_guid = ""
                raw_props = {}

                if OpenPropertyStore_proto(vtbl_dev[4])(dev, 0, ctypes.byref(prop_store)) == 0 and prop_store:
                    vtbl_ps = ctypes.cast(prop_store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                    ps_GetCount = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))(vtbl_ps[3])
                    ps_GetAt = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(PROPERTYKEY_AUDIO))(vtbl_ps[4])
                    ps_GetValue = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY_AUDIO), ctypes.POINTER(PROPVARIANT_AUDIO))(vtbl_ps[5])
                    prop_count = wintypes.DWORD(0)
                    ps_GetCount(prop_store, ctypes.byref(prop_count))

                    for pidx in range(prop_count.value):
                        pk = PROPERTYKEY_AUDIO()

                        if ps_GetAt(prop_store, pidx, ctypes.byref(pk)) != 0:
                            continue

                        pv = PROPVARIANT_AUDIO()

                        if ps_GetValue(prop_store, ctypes.byref(pk), ctypes.byref(pv)) != 0:
                            continue

                        try:
                            g_str = _guid_vol_to_str(pk.fmtid).lower()
                            pid_num = int(pk.pid)
                            pk_key = f"{g_str},{pid_num}"
                            vt = int(pv.vt)

                            if vt == 31 and pv.val.pwszVal:  # VT_LPWSTR

                                sval = str(pv.val.pwszVal)
                                raw_props[pk_key] = sval

                                if g_str == "{a45c254e-df1c-4efd-8020-67d146a850e0}":
                                    if pid_num == 14:
                                        friendly_name = sval

                                    elif pid_num == 2:
                                        endpoint_desc = sval

                                    elif pid_num == 24:
                                        enumerator_name = sval

                                elif g_str == "{026e516e-b814-414b-83cd-856d6fef4822}" and pid_num == 2:
                                    adapter_name = sval

                                elif g_str == "{b3f8fa53-0004-438e-9003-51a46e139bfc}":
                                    if pid_num == 2:
                                        hardware_id = sval

                                    elif pid_num == 6 and not instance_id:
                                        instance_id = sval

                                elif g_str == "{78c34fc8-104a-4aca-9ea4-524d52996e57}" and pid_num == 256:
                                    instance_id = sval

                                elif g_str == "{a8b865dd-2e3d-4094-ad97-e593a70c75d6}":
                                    if pid_num == 5:
                                        driver_inf = sval

                                    elif pid_num == 6:
                                        driver_section = sval

                                    elif pid_num == 3:
                                        driver_version = sval

                                    elif pid_num == 9:
                                        driver_provider = sval

                                elif g_str == "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e}":
                                    if pid_num == 4:
                                        endpoint_guid = sval

                                    elif pid_num == 8:
                                        jack_subtype = sval

                                elif g_str == "{8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c}" and pid_num == 2:
                                    container_id = sval

                            elif vt in (19, 3, 18, 2):  # UI4, I4, UI2, I2

                                uval = int(pv.val.ulVal)
                                raw_props[pk_key] = uval

                                if g_str == "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e}":
                                    if pid_num == 0:
                                        form_factor = uval

                                    elif pid_num == 7:
                                        supports_event_driven = bool(uval)

                            elif vt == 11:  # VT_BOOL

                                bval = bool(pv.val.boolVal != 0)
                                raw_props[pk_key] = bval

                            elif vt == 72 and pv.val.puuid:  # VT_CLSID

                                cval = _guid_vol_to_str(pv.val.puuid.contents)
                                raw_props[pk_key] = cval

                                if g_str == "{8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c}" and pid_num == 2 and not container_id:
                                    container_id = cval

                            elif vt == 65 and pv.val.blob.cbSize >= ctypes.sizeof(WAVEFORMATEX_AUDIO) and pv.val.blob.pBlobData:
                                # PKEY_AudioEngine_DeviceFormat ({f19f064d-082c-4e27-bc73-6882a1bb8e4c}, 0) or OEMFormat
                                is_engine_fmt = (g_str == "{f19f064d-082c-4e27-bc73-6882a1bb8e4c}" and pid_num == 0)
                                is_oem_fmt = (g_str == "{e4870e26-3cc5-4cd2-ba46-ca0a9a70ed04}" and pid_num == 3)

                                if is_engine_fmt or (is_oem_fmt and sample_rate_hz == 0):
                                    wfx = ctypes.cast(pv.val.blob.pBlobData, ctypes.POINTER(WAVEFORMATEX_AUDIO)).contents

                                    if wfx.nSamplesPerSec > 0 and wfx.nChannels > 0:
                                        sample_rate_hz = int(wfx.nSamplesPerSec)
                                        bit_depth = int(wfx.wBitsPerSample)
                                        valid_bits = bit_depth
                                        channels = int(wfx.nChannels)
                                        avg_bytes_per_sec = int(wfx.nAvgBytesPerSec)
                                        block_align = int(wfx.nBlockAlign)
                                        format_tag = int(wfx.wFormatTag)

                                        if wfx.wFormatTag == 0xFFFE and pv.val.blob.cbSize >= ctypes.sizeof(WAVEFORMATEXTENSIBLE_AUDIO):
                                            wfext = ctypes.cast(pv.val.blob.pBlobData, ctypes.POINTER(WAVEFORMATEXTENSIBLE_AUDIO)).contents

                                            if wfext.wValidBitsPerSample > 0:
                                                valid_bits = int(wfext.wValidBitsPerSample)

                                            channel_mask = int(wfext.dwChannelMask)
                                            subformat_guid = _guid_vol_to_str(wfext.SubFormat)

                        except Exception:
                            pass

                        finally:
                            try:
                                ctypes.windll.ole32.PropVariantClear(ctypes.byref(pv))

                            except Exception:
                                pass

                # Volume & Mute details for active devices
                vol_pct = None
                vol_db = None
                is_muted = None
                channel_vols_pct = []
                vol_range_db = None

                if is_active:
                    try:
                        if Activate_proto(vtbl_dev[3])(dev, ctypes.byref(IID_IAudioEndpointVolume_VOL), CLSCTX_ALL, None, ctypes.byref(ep_vol)) == 0 and ep_vol:
                            vtbl_vol = ctypes.cast(ep_vol, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

                            # GetChannelCount (vtbl[5])
                            ch_cnt = wintypes.UINT(0)
                            ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT))(vtbl_vol[5])(ep_vol, ctypes.byref(ch_cnt))

                            # GetMasterVolumeLevel (dB, vtbl[8])
                            cur_db = ctypes.c_float(0.0)

                            if ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(vtbl_vol[8])(ep_vol, ctypes.byref(cur_db)) == 0:
                                vol_db = round(float(cur_db.value), 2)

                            # GetMasterVolumeLevelScalar (vtbl[9])
                            cur_scalar = ctypes.c_float(0.0)

                            if ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(vtbl_vol[9])(ep_vol, ctypes.byref(cur_scalar)) == 0:
                                vol_pct = round(float(cur_scalar.value) * 100.0, 1)

                            # GetChannelVolumeLevelScalar (vtbl[13])
                            GetChScalar_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_float))

                            for c_idx in range(min(8, int(ch_cnt.value))):
                                c_sc = ctypes.c_float(0.0)

                                if GetChScalar_proto(vtbl_vol[13])(ep_vol, c_idx, ctypes.byref(c_sc)) == 0:
                                    channel_vols_pct.append(round(float(c_sc.value) * 100.0, 1))

                            # GetMute (vtbl[15])
                            cur_mute = wintypes.BOOL(0)

                            if ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vtbl_vol[15])(ep_vol, ctypes.byref(cur_mute)) == 0:
                                is_muted = bool(cur_mute.value)

                            # GetVolumeRange (vtbl[20])
                            min_db = ctypes.c_float(0.0)
                            max_db = ctypes.c_float(0.0)
                            step_db = ctypes.c_float(0.0)

                            if ctypes.WINFUNCTYPE(
                                wintypes.HRESULT, ctypes.c_void_p,
                                ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float)

                            )(vtbl_vol[20])(ep_vol, ctypes.byref(min_db), ctypes.byref(max_db), ctypes.byref(step_db)) == 0:
                                vol_range_db = {
                                    "min_db": round(float(min_db.value), 2),
                                    "max_db": round(float(max_db.value), 2),
                                    "step_db": round(float(step_db.value), 2),

                                }

                    except Exception:
                        pass

                display_name = friendly_name or (f"{endpoint_desc} ({adapter_name})" if endpoint_desc and adapter_name else (endpoint_desc or adapter_name or dev_id))

                # 排除未插入/未连接设备以及 ToDesk 等虚拟驱动
                name_low = display_name.lower()
                adapter_low = (adapter_name or "").lower()
                endpoint_low = (endpoint_desc or "").lower()

                if st_code != 1:
                    continue

                if "todesk" in name_low or "todesk" in adapter_low or "todesk" in endpoint_low:
                    continue

                form_factor_text = _FORM_FACTOR_NAMES.get(form_factor, f"音频端点 ({form_factor})")
                state_text = _DEVICE_STATE_NAMES.get(st_code, f"未知状态 ({st_code})")
                ch_mask_text = _CHANNEL_MASK_NAMES.get(channel_mask, f"0x{channel_mask:X}" if channel_mask else "-")

                if sample_rate_hz > 0 and channels > 0:
                    khz_str = f"{sample_rate_hz / 1000.0:g} kHz"
                    bit_str = f"{bit_depth}-bit" if valid_bits == bit_depth or not valid_bits else f"{bit_depth}-bit ({valid_bits}-bit 有效)"
                    format_summary = f"{channels} 声道, {bit_str}, {sample_rate_hz} Hz ({khz_str})"

                else:
                    format_summary = "未就绪 / 仅在连接激活时协商音频格式"

                devices_result.append({
                    "id": dev_id,
                    "name": display_name,
                    "endpoint_name": endpoint_desc or display_name,
                    "adapter_name": adapter_name or "-",
                    "state": st_code,
                    "state_text": state_text,
                    "is_active": is_active,
                    "is_default": is_default,
                    "is_default_console": is_def_console,
                    "is_default_multimedia": is_def_multi,
                    "is_default_communications": is_def_comms,
                    "default_roles": default_roles,
                    "form_factor": form_factor,
                    "form_factor_text": form_factor_text,
                    "enumerator_name": enumerator_name or "-",
                    "sample_rate_hz": sample_rate_hz,
                    "bit_depth": bit_depth,
                    "valid_bits_per_sample": valid_bits,
                    "channels": channels,
                    "channel_mask": channel_mask,
                    "channel_mask_text": ch_mask_text,
                    "avg_bytes_per_sec": avg_bytes_per_sec,
                    "block_align": block_align,
                    "format_tag": format_tag,
                    "subformat_guid": subformat_guid or "-",
                    "format_summary": format_summary,
                    "volume_pct": vol_pct,
                    "volume_db": vol_db,
                    "is_muted": is_muted,
                    "channel_volumes_pct": channel_vols_pct,
                    "volume_range_db": vol_range_db,
                    "hardware_id": hardware_id or "-",
                    "instance_id": instance_id or "-",
                    "container_id": container_id or "-",
                    "driver_inf": driver_inf or "-",
                    "driver_section": driver_section or "-",
                    "driver_version": driver_version or "-",
                    "driver_provider": driver_provider or "-",
                    "endpoint_guid": endpoint_guid or "-",
                    "jack_subtype": jack_subtype or "-",
                    "supports_event_driven": supports_event_driven,
                    "raw_property_count": len(raw_props),

                })

            except Exception:
                pass

            finally:
                if dev_id_ptr:
                    try:
                        ctypes.windll.ole32.CoTaskMemFree(dev_id_ptr)

                    except Exception:
                        pass

                _com_release_safe(ep_vol)
                _com_release_safe(prop_store)
                _com_release_safe(dev)

        def _sort_key(d):
            st = d.get("state", 99)
            state_order = {1: 0, 8: 1, 2: 2, 4: 3}.get(st, 4)

            return (
                0 if (d.get("is_active") and d.get("is_default")) else 1,
                state_order,
                str(d.get("name", "")).lower()

            )

        devices_result.sort(key=_sort_key)

        if not active_only:
            _CACHED_AUDIO_DEVICES = devices_result

        return devices_result

    except Exception as e:
        log_bridge(f"枚举音频输出设备异常: {e}")

        return _CACHED_AUDIO_DEVICES if not active_only else [d for d in _CACHED_AUDIO_DEVICES if d.get("is_active")]

    finally:
        _com_release_safe(collection)
        _com_release_safe(deviceEnumerator)

        try:
            ctypes.windll.ole32.CoUninitialize()

        except Exception:
            pass

def set_default_audio_output_device(device_id: str) -> dict:
    """通过 Windows CoreAudio IPolicyConfig COM 接口切换系统默认音频输出设备（同步切换控制台/多媒体/通信三角色）"""

    if not device_id or not str(device_id).strip():
        return {"ok": False, "error": "设备 ID 不能为空"}

    target_id = str(device_id).strip()
    policy_config = ctypes.c_void_p()

    try:
        ctypes.windll.ole32.CoInitialize(None)
        hr = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(CLSID_PolicyConfigClient_VOL),
            None,
            CLSCTX_ALL,
            ctypes.byref(IID_IPolicyConfig_VOL),
            ctypes.byref(policy_config)

        )
        vtbl_idx = 13

        if hr != 0 or not policy_config:
            hr = ctypes.windll.ole32.CoCreateInstance(
                ctypes.byref(CLSID_PolicyConfigClient_VOL),
                None,
                CLSCTX_ALL,
                ctypes.byref(IID_IPolicyConfigVista_VOL),
                ctypes.byref(policy_config)

            )
            vtbl_idx = 12

        if hr != 0 or not policy_config:
            return {"ok": False, "error": f"无法创建 IPolicyConfig 实例 (HRESULT=0x{hr & 0xFFFFFFFF:08X})"}

        vtbl = ctypes.cast(policy_config, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        SetDefaultEndpoint_proto = ctypes.WINFUNCTYPE(wintypes.HRESULT, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD)
        fn_set = SetDefaultEndpoint_proto(vtbl[vtbl_idx])
        hr0 = fn_set(policy_config, target_id, 0)  # eConsole
        hr1 = fn_set(policy_config, target_id, 1)  # eMultimedia
        hr2 = fn_set(policy_config, target_id, 2)  # eCommunications

        if hr0 != 0 and hr1 != 0:
            return {"ok": False, "error": f"切换音频输出设备失败 (HRESULT=0x{hr1 & 0xFFFFFFFF:08X})"}

        updated_devices = get_audio_output_devices_info(active_only=True)
        cur_vol, cur_mute = get_system_master_volume_and_mute()
        broadcast_ws_event({
            "type": "audio_devices_sync",
            "audio_devices": updated_devices,
            "system_volume": cur_vol,
            "is_muted": cur_mute,

        })
        broadcast_ws_event({
            "type": "system_volume_sync",
            "system_volume": cur_vol,
            "is_muted": cur_mute,

        })

        return {"ok": True, "device_id": target_id, "audio_devices": updated_devices}

    except Exception as e:
        log_bridge(f"切换默认音频输出设备异常: {e}")

        return {"ok": False, "error": str(e)}

    finally:
        _com_release_safe(policy_config)

        try:
            ctypes.windll.ole32.CoUninitialize()

        except Exception:
            pass

def apply_theme_file(file_path: str) -> dict:
    """读取并导入 .thefentheme 或 .json 配置文件，并同步广播至所有窗口"""
    global LATEST_SETTINGS, LATEST_OFFSET_MS
    if not file_path or not os.path.isfile(file_path):
        return {"ok": False, "error": f"找不到主题配置文件: {file_path}"}
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        return {"ok": False, "error": f"解析主题配置失败: {e}"}
    if not isinstance(data, dict):
        return {"ok": False, "error": "主题文件格式无效"}
    raw_s = data.get("settings", data)
    if not isinstance(raw_s, dict):
        return {"ok": False, "error": "未包含有效的配置项"}
    # 保持用户的桌面歌词、任务栏歌词和胶囊开关状态，预设方案切换不强制关闭已有歌词
    for toggle_key in ("dtEnabled", "tbEnabled", "capsuleEnabled"):
        if toggle_key in raw_s:
            if not raw_s.get(toggle_key) and LATEST_SETTINGS.get(toggle_key):
                raw_s[toggle_key] = True
    # 保持用户的设备锁定与媒体应用锁定状态，预设方案切换绝不篡改用户的硬件设备和媒体绑定
    for lock_key in ("lockedMediaApp", "lockedAudioDeviceId", "audioDeviceLocked", "selectedMediaApp", "selectedAudioDeviceId", "audioDeviceLockFeatureEnabled", "mediaSessionLockFeatureEnabled"):
        if lock_key in LATEST_SETTINGS:
            if not raw_s.get(lock_key) and LATEST_SETTINGS.get(lock_key):
                raw_s[lock_key] = LATEST_SETTINGS[lock_key]
    for k, v in raw_s.items():
        if k in FACTORY_DEFAULT_SETTINGS:
            LATEST_SETTINGS[k] = v
    if "lyricOffsetMs" in data and isinstance(data["lyricOffsetMs"], (int, float)):
        LATEST_OFFSET_MS = sanitize_lyric_offset(data["lyricOffsetMs"])
        LATEST_SETTINGS["lyricOffsetMs"] = LATEST_OFFSET_MS
    elif "lyricOffsetMs" in raw_s and isinstance(raw_s["lyricOffsetMs"], (int, float)):
        LATEST_OFFSET_MS = sanitize_lyric_offset(raw_s["lyricOffsetMs"])
        LATEST_SETTINGS["lyricOffsetMs"] = LATEST_OFFSET_MS

    # 自动将导入运行的 .ap 方案另存至 thefen_presets 方案目录中并加入列表
    imported_preset_name = ""
    try:
        raw_stem = os.path.splitext(os.path.basename(file_path))[0].strip()
        safe_preset_name = re.sub(r'[\/:*?"<>|]', "_", raw_stem)
        if safe_preset_name:
            imported_preset_name = safe_preset_name
            LATEST_SETTINGS["activePresetName"] = safe_preset_name
            for pdir in (os.path.join(APP_DATA_DIR, "thefen_presets"), os.path.join(EXE_BASE_DIR, "thefen_presets")):
                try:
                    os.makedirs(pdir, exist_ok=True)
                    for ext in [".json", ".ap"]:
                        preset_file = os.path.join(pdir, f"{safe_preset_name}{ext}")
                        with open(preset_file, "w", encoding="utf-8") as pf:
                            json.dump(data, pf, ensure_ascii=False, indent=2)
                except Exception:
                    pass
    except Exception as ep:
        log_bridge(f"自动转存预设方案异常: {ep}")

    save_current_settings_to_file()

    # 方案应用后严格驱动宿主主进程同步子进程调度 (桌面歌词、任务栏歌词、胶囊)
    if HOST_CMD_HANDLER:
        try:
            HOST_CMD_HANDLER({"action": "host_apply_child_processes", "settings": LATEST_SETTINGS})
        except Exception as e:
            log_bridge(f"同步子进程调度异常: {e}")

    # 广播给已连接的窗口 (主播放页, 设置页, 迷你控件, 桌面歌词, 任务栏歌词)
    try:
        cur_vol, cur_mute = get_system_master_volume_and_mute()
        sys_theme = read_windows_theme_and_accent()
        broadcast_ws_event({
            "type": "settings_sync",
            "system_gpus": SYSTEM_GPUS_DATA,
            "audio_devices": _CACHED_AUDIO_DEVICES or get_audio_output_devices_info(),
            "system_theme": sys_theme,
            "system_volume": cur_vol,
            "is_muted": cur_mute,
            "settings": LATEST_SETTINGS,
            "lyricOffsetMs": LATEST_OFFSET_MS,
            "system_fonts": get_installed_system_fonts(),
            "themeRgb": LATEST_THEME_RGB or sys_theme.get("accentRgb", "96, 205, 255"),
            "active_preset_name": imported_preset_name
        })
    except Exception as e:
        log_bridge(f"主题导入广播异常: {e}")

    fn = os.path.basename(file_path)
    return {"ok": True, "filename": fn, "preset_name": imported_preset_name, "message": f"成功导入主题配置: {fn}"}

async def handle_ws_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    global LATEST_SETTINGS, LATEST_OFFSET_MS, LATEST_THEME_RGB, LAST_CONFIG_MTIME, TASKBAR_LIVE_STATUS

    try:
        req_bytes = await reader.readuntil(b"\r\n\r\n")
        req_str = req_bytes.decode("utf-8", errors="ignore")
        ws_key = None

        for line in req_str.split("\r\n"):
            if line.lower().startswith("sec-websocket-key:"):
                ws_key = line.split(":", 1)[1].strip()
                break

        if not ws_key:
            writer.close()
            return

        accept = base64.b64encode(hashlib.sha1((ws_key + WS_MAGIC).encode("utf-8")).digest()).decode("ascii")
        writer.write(
            f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode("utf-8")

        )
        await writer.drain()
        CONNECTED_CLIENTS.add(writer)

        if LATEST_SMTC_STATE:
            writer.write(encode_ws_frame(json.dumps(LATEST_SMTC_STATE, ensure_ascii=False)))

        if LATEST_SETTINGS:
            sys_theme = read_windows_theme_and_accent()
            cur_vol, cur_mute = get_system_master_volume_and_mute()
            writer.write(encode_ws_frame(json.dumps({
                "type": "settings_sync",
                "system_gpus": SYSTEM_GPUS_DATA,
                "audio_devices": _CACHED_AUDIO_DEVICES or get_audio_output_devices_info(),
                "system_theme": sys_theme,
                "system_volume": cur_vol,
                "is_muted": cur_mute,
                "settings": LATEST_SETTINGS,
                "lyricOffsetMs": LATEST_OFFSET_MS,
                "system_fonts": get_installed_system_fonts(),
                "themeRgb": LATEST_THEME_RGB or sys_theme.get("accentRgb", "96, 205, 255"),
                "active_preset_name": LATEST_SETTINGS.get("activePresetName", "")
            }, ensure_ascii=False)))

        if TASKBAR_LIVE_STATUS:
            writer.write(encode_ws_frame(json.dumps(TASKBAR_LIVE_STATUS, ensure_ascii=False)))

        await writer.drain()

        while True:
            msg_text = await decode_ws_frame(reader)

            if msg_text is None:
                break

            if not msg_text.strip():
                continue

            try:
                obj = json.loads(msg_text)
                msg_type = obj.get("type")

                if msg_type == "cmd":
                    payload = obj.get("payload", {})
                    action = payload.get("action", "") if isinstance(payload, dict) else ""

                    if action == "get_audio_devices":
                        devs = get_audio_output_devices_info(active_only=True)
                        cur_vol, cur_mute = get_system_master_volume_and_mute()
                        writer.write(encode_ws_frame(json.dumps({
                            "type": "audio_devices_sync",
                            "audio_devices": devs,
                            "devices": devs,
                            "system_volume": cur_vol,
                            "is_muted": cur_mute,

                        }, ensure_ascii=False)))
                        await writer.drain()

                    elif action in ("set_audio_device", "set_audio_output_device"):
                        dev_id = payload.get("device_id") or payload.get("deviceId") or ""
                        res = set_default_audio_output_device(dev_id)
                        if dev_id:
                            LATEST_SETTINGS["selectedAudioDeviceId"] = dev_id
                            save_current_settings_to_file()
                        devs = get_audio_output_devices_info(active_only=True)
                        broadcast_ws_event({
                            "type": "audio_devices_sync",
                            "audio_devices": devs,
                            "devices": devs,
                            "switch_result": res
                        })
                    elif action in ("host_restart_smtc", "restart_smtc"):
                        res = restart_smtc_worker()
                        writer.write(encode_ws_frame(json.dumps({
                            "type": "smtc_restarted",
                            "ok": res.get("ok", True),
                            "restarts": res.get("restarts", 0)
                        }, ensure_ascii=False)))
                        await writer.drain()
                    else:
                        send_smtc_command(payload)

                elif msg_type in ("host_restart_smtc", "restart_smtc"):
                    res = restart_smtc_worker()
                    writer.write(encode_ws_frame(json.dumps({
                        "type": "smtc_restarted",
                        "ok": res.get("ok", True),
                        "restarts": res.get("restarts", 0)
                    }, ensure_ascii=False)))
                    await writer.drain()

                elif msg_type == "set_system_volume":
                    vol = obj.get("volume")
                    mute = obj.get("mute")

                    if vol is not None:
                        try:
                            set_system_master_volume(float(vol), mute)

                        except Exception:
                            pass

                elif msg_type == "get_audio_devices":
                    devs = get_audio_output_devices_info(active_only=True)
                    cur_vol, cur_mute = get_system_master_volume_and_mute()
                    writer.write(encode_ws_frame(json.dumps({
                        "type": "audio_devices_sync",
                        "audio_devices": devs,
                        "devices": devs,
                        "system_volume": cur_vol,
                        "is_muted": cur_mute,

                    }, ensure_ascii=False)))
                    await writer.drain()

                elif msg_type == "set_audio_output_device":
                    dev_id = obj.get("deviceId") or obj.get("device_id") or ""
                    res = set_default_audio_output_device(dev_id)
                    if dev_id:
                        LATEST_SETTINGS["selectedAudioDeviceId"] = dev_id
                        save_current_settings_to_file()

                    writer.write(encode_ws_frame(json.dumps({
                        "type": "audio_device_switch_result",
                        "ok": res.get("ok", False),
                        "device_id": dev_id,
                        "error": res.get("error", ""),
                        "audio_devices": res.get("audio_devices", _CACHED_AUDIO_DEVICES),

                    }, ensure_ascii=False)))
                    await writer.drain()

                elif msg_type == "live_preview":
                    key = obj.get("key")
                    val = obj.get("value")

                    if key is not None:
                        LATEST_SETTINGS[key] = val
                        broadcast_ws_event({"type": "field_sync", "key": key, "value": val}, exclude_writer=writer)

                elif msg_type == "settings_update":
                    s_dict = obj.get("settings", {})
                    off_ms = obj.get("lyricOffsetMs", LATEST_OFFSET_MS)
                    active_p = obj.get("activePresetName") or s_dict.get("activePresetName") or LATEST_SETTINGS.get("activePresetName", "")
                    # 关键保护：保留锁定的媒体应用与音频设备状态，绝不能被设置面板的全局更新冲掉
                    for lock_key in ("lockedMediaApp", "lockedAudioDeviceId", "audioDeviceLocked", "selectedMediaApp", "selectedAudioDeviceId", "audioDeviceLockFeatureEnabled", "mediaSessionLockFeatureEnabled"):
                        if lock_key in LATEST_SETTINGS and (lock_key not in s_dict or not s_dict.get(lock_key)):
                            if LATEST_SETTINGS.get(lock_key):
                                s_dict[lock_key] = LATEST_SETTINGS[lock_key]
                    LATEST_SETTINGS = {**FACTORY_DEFAULT_SETTINGS, **s_dict}
                    if active_p:
                        LATEST_SETTINGS["activePresetName"] = active_p
                    LATEST_OFFSET_MS = off_ms
                    save_current_settings_to_file()
                    broadcast_ws_event({
                        "type": "settings_sync",
                        "system_gpus": SYSTEM_GPUS_DATA,
                        "audio_devices": _CACHED_AUDIO_DEVICES or get_audio_output_devices_info(),
                        "system_theme": read_windows_theme_and_accent(),
                        "settings": LATEST_SETTINGS,
                        "lyricOffsetMs": LATEST_OFFSET_MS,
                        "system_fonts": get_installed_system_fonts(),
                        "themeRgb": LATEST_THEME_RGB,
                        "active_preset_name": LATEST_SETTINGS.get("activePresetName", "")
                    })
                    if HOST_CMD_HANDLER:
                        HOST_CMD_HANDLER({"action": "host_save_full_settings", "settings": LATEST_SETTINGS, "lyricOffsetMs": off_ms})
                    if os.path.exists(CONFIG_FILE):
                        LAST_CONFIG_MTIME = os.path.getmtime(CONFIG_FILE)
                elif msg_type in ("field_update", "setting_change"):
                    key = obj.get("key")
                    val = obj.get("value")

                    if key:
                        LATEST_SETTINGS[key] = val

                        if key == "lyricOffsetMs":
                            LATEST_OFFSET_MS = sanitize_lyric_offset(val)

                        elif key == "lockedMediaApp":
                            send_udp_to_ps(f"lock:{val}" if val else "unlock")

                        save_current_settings_to_file()
                        broadcast_ws_event({
                            "type": "field_sync",
                            "key": key,
                            "value": val,
                            "sender": obj.get("sender", "")

                        }, exclude_writer=writer)

                        if HOST_CMD_HANDLER:
                            HOST_CMD_HANDLER({"action": "host_sync_child_field", "key": key, "value": val})

                elif msg_type == "toggle_capsule":
                    val = bool(obj.get("enabled"))
                    LATEST_SETTINGS["capsuleEnabled"] = val
                    save_current_settings_to_file()
                    broadcast_ws_event({"type": "field_sync", "key": "capsuleEnabled", "value": val})

                    if HOST_CMD_HANDLER:
                        HOST_CMD_HANDLER({"action": "host_sync_child_field", "key": "capsuleEnabled", "value": val})

                elif msg_type == "lock_media_app":
                    app_to_lock = obj.get("appId", "")
                    LATEST_SETTINGS["lockedMediaApp"] = app_to_lock
                    send_udp_to_ps(f"lock:{app_to_lock}" if app_to_lock else "unlock")
                    save_current_settings_to_file()
                    broadcast_ws_event({
                        "type": "field_sync",
                        "key": "lockedMediaApp",
                        "value": app_to_lock

                    })

                elif msg_type in ("lyric_offset", "lyricOffsetMs"):
                    off_val = obj.get("offset_ms", obj.get("lyricOffsetMs", obj.get("value", 0)))
                    LATEST_OFFSET_MS = sanitize_lyric_offset(off_val)
                    LATEST_SETTINGS["lyricOffsetMs"] = LATEST_OFFSET_MS
                    try:
                        save_current_settings_to_file()
                    except Exception:
                        pass
                    broadcast_ws_event({
                        "type": "lyric_offset",
                        "offset_ms": LATEST_OFFSET_MS,
                        "lyricOffsetMs": LATEST_OFFSET_MS

                    }, exclude_writer=writer)

                    if HOST_CMD_HANDLER:
                        HOST_CMD_HANDLER({"action": "host_sync_child_field", "key": "lyricOffsetMs", "value": LATEST_OFFSET_MS})

                elif msg_type == "theme_sync":
                    new_rgb = obj.get("themeRgb", "96, 205, 255")
                    if new_rgb and new_rgb != LATEST_THEME_RGB:
                        LATEST_THEME_RGB = new_rgb
                        try:
                            save_current_settings_to_file()
                        except Exception:
                            pass
                    broadcast_ws_event({"type": "theme_sync", "themeRgb": LATEST_THEME_RGB})

                elif msg_type == "app_theme_sync":
                    new_rgb = obj.get("themeRgb", "")
                    if new_rgb:
                        broadcast_ws_event({"type": "app_theme_sync", "themeRgb": new_rgb})

                elif msg_type in ("set_audio_device", "set_audio_output_device"):
                    dev_id = obj.get("device_id") or obj.get("deviceId") or ""
                    res = set_default_audio_output_device(dev_id)
                    if dev_id:
                        LATEST_SETTINGS["selectedAudioDeviceId"] = dev_id
                        try:
                            save_current_settings_to_file()
                        except Exception:
                            pass
                    devs = get_audio_output_devices_info(active_only=True)
                    broadcast_ws_event({
                        "type": "audio_devices_sync",
                        "audio_devices": devs,
                        "devices": devs,
                        "switch_result": res
                    })

                elif msg_type in ("get_audio_devices", "get_audio_output_devices"):
                    devs = get_audio_output_devices_info(active_only=True)
                    cur_vol, cur_mute = get_system_master_volume_and_mute()
                    writer.write(encode_ws_frame(json.dumps({
                        "type": "audio_devices_sync",
                        "audio_devices": devs,
                        "devices": devs,
                        "system_volume": cur_vol,
                        "is_muted": cur_mute,
                    }, ensure_ascii=False)))
                    await writer.drain()

                elif msg_type in ("fps_report", "taskbar_status_report", "debug_action"):
                    if msg_type == "taskbar_status_report":
                        TASKBAR_LIVE_STATUS = obj

                    broadcast_ws_event(obj, exclude_writer=writer)

                elif msg_type == "import_theme_file":
                    theme_path = obj.get("path")
                    res = apply_theme_file(theme_path)
                    broadcast_ws_event({
                        "type": "theme_import_result",
                        "success": res.get("ok", False),
                        "filename": res.get("filename") or (os.path.basename(theme_path) if theme_path else ""),
                        "message": res.get("message") or res.get("error", "未知导入状态"),
                        "active_preset_name": res.get("preset_name", "")
                    })
                elif msg_type == "get_monitors_info":
                    m_list = get_monitors_list()
                    writer.write(encode_ws_frame(json.dumps({"type": "monitors_info", "data": m_list}, ensure_ascii=False)))
                    await writer.drain()

                elif msg_type == "get_today_recap":
                    recap_platform = obj.get("platform")
                    recap_date = obj.get("date")
                    recap_obj = {"type": "today_recap_data", "data": get_today_recap_data(recap_platform, recap_date)}
                    writer.write(encode_ws_frame(json.dumps(recap_obj, ensure_ascii=False)))
                    await writer.drain()

                elif msg_type == "request_sync":
                    sync_live_child_settings_state()

                    if LATEST_THEME_RGB:
                        writer.write(encode_ws_frame(json.dumps({"type": "theme_sync", "themeRgb": LATEST_THEME_RGB}, ensure_ascii=False)))

                    if LATEST_SMTC_STATE:
                        writer.write(encode_ws_frame(json.dumps(LATEST_SMTC_STATE, ensure_ascii=False)))

                    cur_vol, cur_mute = get_system_master_volume_and_mute()

                    if LATEST_SETTINGS:
                        sys_theme = read_windows_theme_and_accent()
                        writer.write(encode_ws_frame(json.dumps({
                            "type": "settings_sync",
                            "system_gpus": SYSTEM_GPUS_DATA,
                            "audio_devices": get_audio_output_devices_info(),
                            "system_theme": sys_theme,
                            "system_volume": cur_vol,
                            "is_muted": cur_mute,
                            "settings": LATEST_SETTINGS,
                            "lyricOffsetMs": LATEST_OFFSET_MS,
                            "system_fonts": get_installed_system_fonts(),
                            "themeRgb": LATEST_THEME_RGB or sys_theme.get("accentRgb", "96, 205, 255"),
                            "active_preset_name": LATEST_SETTINGS.get("activePresetName", "")
                        }, ensure_ascii=False)))

                    else:
                        writer.write(encode_ws_frame(json.dumps({
                            "type": "system_volume_sync",
                            "system_volume": cur_vol,
                            "is_muted": cur_mute

                        }, ensure_ascii=False)))

                    if TASKBAR_LIVE_STATUS:
                        writer.write(encode_ws_frame(json.dumps(TASKBAR_LIVE_STATUS, ensure_ascii=False)))

                    await writer.drain()

                elif "action" in obj:
                    send_smtc_command(obj)

            except Exception:
                pass

    except Exception:
        pass

    finally:
        CONNECTED_CLIENTS.discard(writer)

        try:
            writer.close()

        except Exception:
            pass

async def system_volume_watcher_loop():
    last_vol = None
    last_mute = None
    last_audio_sig = None
    tick_counter = 0

    try:
        get_audio_output_devices_info(active_only=True)
        last_audio_sig = _get_quick_audio_topology_signature()
        # 恢复上次记忆的音频输出设备
        target_dev_id = ""
        if LATEST_SETTINGS.get("audioDeviceLocked") and LATEST_SETTINGS.get("lockedAudioDeviceId"):
            target_dev_id = LATEST_SETTINGS.get("lockedAudioDeviceId")
        elif LATEST_SETTINGS.get("selectedAudioDeviceId"):
            target_dev_id = LATEST_SETTINGS.get("selectedAudioDeviceId")
        if target_dev_id:
            try:
                set_default_audio_output_device(target_dev_id)
                log_bridge(f"已恢复记忆的音频输出设备: {target_dev_id}")
            except Exception:
                pass

    except Exception:
        pass

    while True:
        try:
            cur_vol, cur_mute = get_system_master_volume_and_mute()

            if last_vol is None or abs(cur_vol - last_vol) >= 0.002 or cur_mute != last_mute:
                last_vol = cur_vol
                last_mute = cur_mute
                broadcast_ws_event({
                    "type": "system_volume_sync",
                    "system_volume": cur_vol,
                    "is_muted": cur_mute

                })

            tick_counter += 1

            if tick_counter % 25 == 0:
                cur_sig = _get_quick_audio_topology_signature()

                if cur_sig and cur_sig != last_audio_sig:
                    last_audio_sig = cur_sig
                    devs = get_audio_output_devices_info(active_only=True)
                    broadcast_ws_event({
                        "type": "audio_devices_sync",
                        "audio_devices": devs,
                        "system_volume": cur_vol,
                        "is_muted": cur_mute,

                    })

                    # 音频输出设备锁定功能：若开启锁定，且锁定设备断联或被系统/其他程序强制替换，则自动暂停播放；若继续播放媒体则拽回锁定设备
                    if LATEST_SETTINGS.get("audioDeviceLocked"):
                        locked_id = LATEST_SETTINGS.get("lockedAudioDeviceId", "")
                        cur_def = next((d for d in devs if d.get("is_default")), None)
                        locked_dev = next((d for d in devs if d.get("id") == locked_id), None) if locked_id else None
                        is_playing_now = bool(LATEST_SMTC_STATE.get("is_playing"))

                        if not hasattr(system_volume_watcher_loop, "_last_seen_def_id"):
                            system_volume_watcher_loop._last_seen_def_id = locked_id
                            system_volume_watcher_loop._audio_swapped_paused = False

                        if locked_id and locked_dev:
                            if cur_def and cur_def.get("id") != locked_id:
                                # 锁定设备在线，但当前输出设备被外部切换
                                if is_playing_now:
                                    if system_volume_watcher_loop._last_seen_def_id == locked_id:
                                        # 刚被替换：立即暂停
                                        log_bridge(f"检测到锁定的音频输出设备被替换为 {cur_def.get('name')}，自动暂停播放")
                                        system_volume_watcher_loop._audio_swapped_paused = True
                                        system_volume_watcher_loop._last_seen_def_id = cur_def.get("id")
                                        send_smtc_command({"action": "pause"})
                                        LATEST_SMTC_STATE["is_playing"] = False
                                        broadcast_ws_event(LATEST_SMTC_STATE)
                                    elif system_volume_watcher_loop._audio_swapped_paused:
                                        # 此前被自动暂停，但用户现在继续播放了媒体（如在音乐软件内点击播放）：立即将设备拽回！
                                        log_bridge(f"检测到用户继续播放媒体，自动将播放设备拽回锁定的设备: {locked_dev.get('name')}")
                                        set_default_audio_output_device(locked_id)
                                        system_volume_watcher_loop._audio_swapped_paused = False
                                        system_volume_watcher_loop._last_seen_def_id = locked_id
                                        devs = get_audio_output_devices_info(active_only=True)
                                        broadcast_ws_event({"type": "audio_devices_sync", "audio_devices": devs})
                            else:
                                system_volume_watcher_loop._last_seen_def_id = locked_id
                                system_volume_watcher_loop._audio_swapped_paused = False
                        elif locked_id and not locked_dev:
                            # 锁定设备离线
                            system_volume_watcher_loop._last_seen_def_id = None
                            if is_playing_now:
                                log_bridge("检测到锁定的音频输出设备彻底断开连接，安全暂停播放")
                                send_smtc_command({"action": "pause"})
                                LATEST_SMTC_STATE["is_playing"] = False
                                broadcast_ws_event(LATEST_SMTC_STATE)

        except Exception:
            pass

        await asyncio.sleep(0.08)

async def main():
    global BRIDGE_EVENT_LOOP
    BRIDGE_EVENT_LOOP = asyncio.get_running_loop()
    init_lyrics_cache_db()
    load_recent_song_cache_from_db(500)

    def _force_kill_stale_port_owner(port: int):
        try:
            my_pid = os.getpid()
            out = subprocess.check_output(['netstat', '-ano', '-p', 'tcp'], errors='ignore')
            for line in out.splitlines():
                if f":{port}" in line and "LISTENING" in line.upper():
                    parts = line.split()
                    if len(parts) >= 5 and parts[-1].isdigit():
                        p = int(parts[-1])
                        if p > 0 and p != my_pid:
                            subprocess.run(['taskkill', '/F', '/PID', str(p)], capture_output=True, creationflags=0x08000000, timeout=1.0)
        except Exception:
            pass

    server = None
    try:
        for attempt in range(12):
            try:
                if attempt == 1:
                    _force_kill_stale_port_owner(PORT)
                server = await asyncio.start_server(handle_ws_client, "127.0.0.1", PORT, reuse_address=True)
                break
            except OSError as e:
                if attempt < 11:
                    await asyncio.sleep(0.15)
                else:
                    log_bridge(f"❌ 严重错误: WS端口={PORT} 绑定失败 (端口被占用或无权限): {e}")
                    return

    except Exception as e:
        log_bridge(f"❌ 严重错误: Bridge 服务启动异常: {e}")
        return

    log_bridge(f"Bridge 服务启动成功: WS端口={PORT}")
    asyncio.create_task(smtc_powershell_loop())
    asyncio.create_task(config_file_watcher_loop())
    asyncio.create_task(system_volume_watcher_loop())
    asyncio.create_task(audio_spectrum_loop())
    async with server:
        await server.serve_forever()

if __name__ == "__main__":
    asyncio.run(main())
