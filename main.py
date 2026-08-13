import os
import sys
import traceback
import subprocess
import signal
import time
import json
from pathlib import Path
from urllib.parse import urlparse
import urllib.request
import shutil
import zipfile
import tempfile
from settings import SettingsManager
import decky_plugin
import logging
from logging.handlers import RotatingFileHandler

# Get environment variable
settingsDir = os.environ["DECKY_PLUGIN_SETTINGS_DIR"]

import asyncio

DEPSPATH = Path(decky_plugin.DECKY_PLUGIN_DIR) / "bin"
if not DEPSPATH.exists():
    DEPSPATH = Path(decky_plugin.DECKY_PLUGIN_DIR) / "backend/out"
GSTPLUGINSPATH = DEPSPATH / "gstreamer-1.0"

# Log file paths
LOG_DIR = Path(decky_plugin.DECKY_PLUGIN_LOG_DIR)
std_out_file_path = LOG_DIR / "decky-streamer-std-out.log"
std_err_file_path = LOG_DIR / "decky-streamer-std-err.log"

# Max log file sizes (in bytes)
MAX_LOG_SIZE = 1 * 1024 * 1024  # 1 MB for main log
MAX_STD_LOG_SIZE = 512 * 1024   # 512 KB for stdout/stderr

# Truncate stdout/stderr files if they exist and are too large
def truncate_if_large(file_path, max_size):
    try:
        if file_path.exists() and file_path.stat().st_size > max_size:
            # Keep the last portion of the file
            with open(file_path, 'rb') as f:
                f.seek(-max_size // 2, 2)  # Seek to last half of max size
                content = f.read()
            with open(file_path, 'wb') as f:
                f.write(b"... [truncated] ...\n")
                f.write(content)
    except Exception:
        pass

truncate_if_large(std_out_file_path, MAX_STD_LOG_SIZE)
truncate_if_large(std_err_file_path, MAX_STD_LOG_SIZE)

std_out_file = open(std_out_file_path, "a")  # Append mode
std_err_file = open(std_err_file_path, "a")  # Append mode

# Setup logger with size-based rotation
logger = decky_plugin.logger
log_file = LOG_DIR / "decky-streamer.log"
log_file_handler = RotatingFileHandler(
    log_file, 
    maxBytes=MAX_LOG_SIZE, 
    backupCount=2
)
log_file_handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
logger.handlers.clear()
logger.addHandler(log_file_handler)
logger.setLevel(logging.INFO)

try:
    sys.path = [str(DEPSPATH / "psutil")] + sys.path
    import psutil
    logger.info("Successfully loaded psutil")
except Exception:
    logger.info(traceback.format_exc())


def find_gst_processes():
    pids = []
    for child in psutil.process_iter():
        try:
            if "Decky-Streamer" in " ".join(child.cmdline()):
                pids.append(child.pid)
        except psutil.NoSuchProcess:
            pass
    return pids


def in_gamemode():
    for child in psutil.process_iter():
        try:
            if "gamescope-session" in " ".join(child.cmdline()):
                return True
        except psutil.NoSuchProcess:
            pass
    return False


def get_cmd_output(cmd, log=True):
    if log:
        logger.debug(f"Command: {cmd}")
    # Clear LD_LIBRARY_PATH to avoid conflicts with system libraries
    env = os.environ.copy()
    env.pop('LD_LIBRARY_PATH', None)
    env.pop('LD_PRELOAD', None)
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, env=env)
    return (result.stdout + result.stderr).strip()


def unload_pa_modules(search_string):
    module_list = get_cmd_output(f"pactl list short modules | grep '{search_string}' | awk '{{print $1}}'").split("\n")
    for module_id in module_list:
        get_cmd_output(f"pactl unload-module {module_id}")


# Streaming platform presets
PLATFORM_URLS = {
    "twitch": "rtmp://ingest.global-contribute.live-video.net/app",
    "youtube": "rtmp://a.rtmp.youtube.com/live2",
    "kick": "rtmp://fa723fc1b171.global-contribute.live-video.net/app",
    "facebook": "rtmps://live-api-s.facebook.com:443/rtmp",
    "custom": ""
}

# Resolution presets (width, height)
RESOLUTION_PRESETS = {
    "720p": {"width": 1280, "height": 720},
    "800p": {"width": 1280, "height": 800},  # Steam Deck native
    "1080p": {"width": 1920, "height": 1080},
    "native": {"width": 0, "height": 0}  # 0 means no scaling
}


def build_rtmp_url(platform, custom_url, stream_key):
    """Build the full RTMP URL with stream key"""
    if platform == "custom":
        url = custom_url.strip() if custom_url else ""
    else:
        url = PLATFORM_URLS.get(platform, "")
    
    url = url.rstrip('/')
    stream_key = stream_key.strip() if stream_key else ""
    if stream_key:
        return f"{url}/{stream_key}"
    return url


def _sanitize_rtmp_url(url: str):
    """Return a safe diagnostic view of RTMP URL (no key/token values)."""
    if not url:
        return {"raw": "", "scheme": "", "host": "", "path_preview": "", "path_depth": 0}
    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.split("/") if p]
    preview_parts = path_parts[:2]
    preview = "/".join(preview_parts)
    if len(path_parts) > 2:
        preview += "/..."
    return {
        "raw": f"{parsed.scheme}://{parsed.netloc}",
        "scheme": parsed.scheme,
        "host": parsed.netloc,
        "path_preview": preview,
        "path_depth": len(path_parts),
    }


def _tail_text(path: Path, line_count: int = 40):
    """Read a small tail chunk from a log file."""
    try:
        if not path.exists():
            return ""
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            end = f.tell()
            read_size = min(end, 32768)
            f.seek(end - read_size)
            data = f.read().decode("utf-8", errors="ignore")
        lines = data.splitlines()
        return "\n".join(lines[-line_count:])
    except Exception:
        return ""


def _is_pipewire_stream_error(stderr_tail: str):
    if not stderr_tail:
        return False
    s = stderr_tail.lower()
    return "gstpipewiresrc" in s and "reason error (-5)" in s


RTMP_MISSING_MESSAGE = (
    "RTMP plugin not available (missing librtmp). "
    "On SteamOS: open Konsole and run: sudo steamos-readonly disable && sudo pacman -S rtmpdump && sudo steamos-readonly enable"
)


def _streaming_env():
    """Build env for GStreamer subprocess: use plugin's bin for libs (e.g. librtmp)."""
    env = os.environ.copy()
    env.pop("LD_PRELOAD", None)
    # Prepend plugin bin so bundled librtmp (and other deps) are found when loading libgstrtmp
    env["LD_LIBRARY_PATH"] = str(DEPSPATH)
    env["GST_PLUGIN_PATH"] = str(GSTPLUGINSPATH)
    return env


def _check_rtmpsink_available():
    """Return True if GStreamer rtmpsink element is available (librtmp loaded)."""
    env = _streaming_env()
    result = subprocess.run(
        ["gst-inspect-1.0", "rtmpsink"],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    return result.returncode == 0


_GST_INSPECT_CACHE = {}


def _gst_inspect_output(element: str):
    """Return cached gst-inspect output for an element, or empty if unavailable."""
    if element in _GST_INSPECT_CACHE:
        return _GST_INSPECT_CACHE[element]
    env = _streaming_env()
    result = subprocess.run(
        ["gst-inspect-1.0", element],
        env=env,
        capture_output=True,
        text=True,
        timeout=5,
    )
    out = result.stdout if result.returncode == 0 else ""
    _GST_INSPECT_CACHE[element] = out
    return out


def _gst_has_element(element: str):
    return bool(_gst_inspect_output(element))


def _gst_element_has_property(element: str, prop: str):
    out = _gst_inspect_output(element)
    if not out:
        return False
    # gst-inspect uses "prop-name : Type" in the "Element Properties" section.
    needle = f"{prop} "
    for line in out.splitlines():
        if line.strip().startswith(needle) and ":" in line:
            return True
    return False


def get_video_scale_caps(resolution):
    """Get the video scaling caps filter based on resolution preset"""
    preset = RESOLUTION_PRESETS.get(resolution, RESOLUTION_PRESETS["720p"])
    if preset["width"] == 0:
        return ""
    return f"video/x-raw,width={preset['width']},height={preset['height']}"


def detect_display_resolution():
    """Detect the current display resolution using xrandr"""
    # Try displays in order: :0 (works when docked), :1 (game display in handheld)
    displays_to_try = [":0", ":1"]
    
    for display in displays_to_try:
        try:
            env = os.environ.copy()
            env.pop('LD_LIBRARY_PATH', None)
            env.pop('LD_PRELOAD', None)
            env['DISPLAY'] = display
            
            # Try xrandr first
            result = subprocess.run(
                "xrandr | grep '*' | awk '{print $1}'",
                shell=True, capture_output=True, text=True, env=env
            )
            if result.returncode == 0 and result.stdout.strip():
                # Parse resolution like "1280x800"
                res = result.stdout.strip().split('\n')[0]
                if 'x' in res:
                    width, height = res.split('x')
                    return {"width": int(width), "height": int(height), "display": display}
            
            # Fallback to xdpyinfo
            result = subprocess.run(
                "xdpyinfo | grep dimensions | awk '{print $2}'",
                shell=True, capture_output=True, text=True, env=env
            )
            if result.returncode == 0 and result.stdout.strip():
                res = result.stdout.strip()
                if 'x' in res:
                    width, height = res.split('x')
                    return {"width": int(width), "height": int(height), "display": display}
        except Exception as e:
            logger.debug(f"Could not detect display resolution on {display}: {e}")
    
    # Default to Steam Deck native
    return {"width": 1280, "height": 800, "display": "default"}


# Webcam overlay size as a fraction of the output width (16:9 overlay).
WEBCAM_SIZE_FRACTIONS = {
    "small": 0.18,
    "medium": 0.25,
    "large": 0.33,
}

WEBCAM_POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")


def _even(n):
    """Round to nearest even int (required by many YUV formats / encoders)."""
    n = int(round(n))
    return n - (n % 2)


def list_webcam_devices():
    """Enumerate v4l2 video-capture devices.

    Prefers `gst-device-monitor-1.0 Video/Source` (reports true capture nodes with
    friendly names); falls back to scanning /dev/video* + /sys names.
    Returns a list of {"path": "/dev/videoN", "name": "..."}.
    """
    devices = []
    seen = set()
    try:
        env = _streaming_env()
        result = subprocess.run(
            ["gst-device-monitor-1.0", "Video/Source"],
            env=env, capture_output=True, text=True, timeout=8,
        )
        current_name = ""
        for raw in result.stdout.splitlines():
            line = raw.strip()
            if line.startswith("Device found:"):
                current_name = ""
            elif line.startswith("name  :") or line.startswith("name :"):
                current_name = line.split(":", 1)[1].strip()
            elif "device.path" in line and "=" in line:
                path = line.split("=", 1)[1].strip()
                if path.startswith("/dev/video") and path not in seen:
                    seen.add(path)
                    devices.append({"path": path, "name": current_name or path})
    except Exception as e:
        logger.debug(f"gst-device-monitor webcam enumeration failed: {e}")

    if not devices:
        # Fallback: scan sysfs for capture-capable nodes.
        try:
            import glob as _glob
            for node in sorted(_glob.glob("/dev/video*")):
                dev_name = os.path.basename(node)
                sys_name_path = f"/sys/class/video4linux/{dev_name}/name"
                friendly = dev_name
                try:
                    with open(sys_name_path) as f:
                        friendly = f.read().strip() or dev_name
                except Exception:
                    pass
                if node not in seen:
                    seen.add(node)
                    devices.append({"path": node, "name": friendly})
        except Exception as e:
            logger.debug(f"sysfs webcam enumeration failed: {e}")

    return devices


def compute_webcam_overlay(out_width, out_height, size, position):
    """Return (xpos, ypos, width, height) for the webcam overlay in output-pixel coords."""
    frac = WEBCAM_SIZE_FRACTIONS.get(size, WEBCAM_SIZE_FRACTIONS["medium"])
    ow = _even(out_width * frac)
    oh = _even(ow * 9 / 16)
    margin = _even(out_width * 0.025)
    if position not in WEBCAM_POSITIONS:
        position = "bottom-right"
    right = _even(out_width - ow - margin)
    bottom = _even(out_height - oh - margin)
    coords = {
        "top-left": (margin, margin),
        "top-right": (right, margin),
        "bottom-left": (margin, bottom),
        "bottom-right": (right, bottom),
    }
    xpos, ypos = coords[position]
    return max(0, xpos), max(0, ypos), ow, oh


# Scene card presets: id -> default full-screen text.
SCENE_CARDS = {
    "brb": "Be Right Back",
    "starting": "Starting Soon",
    "ending": "Thanks for Watching",
}

# Overlay font size as a fraction of output height.
_OVERLAY_FONT_FRACTIONS = {"small": 0.035, "medium": 0.05, "large": 0.075}


def _gst_quote(text):
    """Quote arbitrary text for a shell(single) -> gst-launch(double) command.

    Strips characters that would break either quoting layer, then wraps as
    '"..."' so the double quotes survive to gst-launch as one property value.
    """
    for c in ('"', "'", "\\", "`", "$"):
        text = text.replace(c, "")
    return f"'\"{text}\"'"


def _overlay_alignment(position):
    """Map a corner position to (valignment, halignment) for text/clock overlays."""
    va = "top" if position.startswith("top") else "bottom"
    ha = "left" if position.endswith("left") else "right"
    return va, ha


def _overlay_font_px(size, out_height):
    return max(18, int(out_height * _OVERLAY_FONT_FRACTIONS.get(size, 0.05)))


class Plugin:
    _streaming_process = None
    _platform: str = "twitch"  # twitch, youtube, kick, facebook, custom

    @staticmethod
    def _friendly_error_from_stderr(stderr_content):
        """Parse GStreamer stderr and return a short user-facing message for known issues."""
        if not stderr_content:
            return ""
        s = stderr_content.lower()
        if ("rtmpsink" in s and ("no element" in s or "erroneous pipeline" in s)) or "librtmp" in s or "libgstrtmp" in s:
            return RTMP_MISSING_MESSAGE
        return ""
    _rtmpUrl: str = ""
    _customRtmpUrl: str = ""
    _streamKeys: dict = {}  # per-platform stream keys: {platform: key}
    _videoBitrate: int = 4500  # kbps - good for 720p60
    _audioBitrate: int = 160  # kbps
    _resolution: str = "720p"  # 720p, 1080p
    _framerate: int = 60
    _keyframeInterval: int = 0  # 0 = use encoder default (typically 30), otherwise specific value
    _bframes: int = 0  # 0 = use encoder default, otherwise specific value (0-3)
    _webcamEnabled: bool = False
    _webcamDevice: str = ""  # v4l2 device path (e.g. /dev/video0); "" = auto-select first capture device
    _webcamPosition: str = "bottom-right"  # top-left, top-right, bottom-left, bottom-right
    _webcamSize: str = "medium"  # small, medium, large (fraction of output width)
    _webcamFramerate: int = 30  # webcam capture/composite framerate
    # Text/timer/logo overlays
    _overlayTextEnabled: bool = False
    _overlayText: str = ""
    _overlayTextPosition: str = "top-left"  # top-left, top-right, bottom-left, bottom-right
    _overlayTextSize: str = "medium"  # small, medium, large
    _overlayTimerEnabled: bool = False
    _overlayTimerMode: str = "elapsed"  # elapsed | clock
    _overlayTimerPosition: str = "top-right"
    _overlayLogoEnabled: bool = False
    _overlayLogoPosition: str = "bottom-left"
    # Local recording while streaming
    _recordEnabled: bool = False
    _recordFilePath: str = ""  # populated when a recording is active
    # Scene cards (BRB / Starting Soon / Ending / custom)
    _sceneCardActive: str = ""  # "" = off; else brb|starting|ending|custom
    _sceneCardCustomText: str = ""
    # Self-update
    _updateBaseUrl: str = ""  # override for the update source; else build_info.update_base_url
    _micEnabled: bool = False
    _micGain: float = 13.0
    _noiseReductionPercent: int = 50
    _micSource: str = "NA"
    _deckySinkModuleName: str = "Decky-Streaming-Sink"
    _echoCancelledAudioName: str = "Echo-Cancelled-Audio"
    _echoCancelledMicName: str = "Echo-Cancelled-Mic"
    _optional_denoise_binary_path = None  # resolved at runtime in _resolve_denoise_path
    _legacy_denoise_binary_path = decky_plugin.DECKY_USER_HOME + "/homebrew/data/decky-streamer/librnnoise_ladspa.so"
    _bundled_denoise_binary_path = str(DEPSPATH / "librnnoise_ladspa.so")
    _watchdog_task = None
    _wakeup_count = 1
    _settings = None
    _stream_start_time = None
    _stream_error: bool = False
    _last_error_message: str = ""
    _stream_session_id: str = ""
    _stderr_last_mtime: float = 0.0
    _watchdog_tick: int = 0
    _user_requested_stop: bool = False
    _recovery_pending: bool = False
    _capture_backend_preference: str = "pipewire"  # pipewire | ximagesrc
    _recovery_attempts: int = 0
    _reconnect_active: bool = False
    _reconnect_started_at: float = 0.0
    _reconnect_next_attempt_at: float = 0.0
    _reconnect_attempts: int = 0
    _reconnect_grace_seconds: int = 90
    _rtmp_disconnect_streak: int = 0
    _last_rtmp_disconnect_at: float = 0.0
    _force_software_encoder: bool = False
    _effective_fps_override: int = 0
    

    async def get_wakeup_count(self):
        return self._wakeup_count

    async def set_wakeup_count(self, new_count):
        self._wakeup_count = new_count

    async def clear_rogue_gst_processes(self):
        gst_pids = find_gst_processes()
        curr_pid = self._streaming_process.pid if self._streaming_process is not None else None
        for pid in gst_pids:
            if pid != curr_pid:
                logger.info(f"Killing rogue process {pid}")
                os.kill(pid, signal.SIGKILL)

    def _clear_reconnect_state(self):
        self._reconnect_active = False
        self._reconnect_started_at = 0.0
        self._reconnect_next_attempt_at = 0.0
        self._reconnect_attempts = 0

    def _schedule_reconnect(self, reason: str, force_delay: int = None):
        now = time.time()
        if not self._reconnect_active:
            self._reconnect_active = True
            self._reconnect_started_at = now
            self._reconnect_attempts = 0

        elapsed = now - self._reconnect_started_at
        if elapsed >= self._reconnect_grace_seconds:
            self._recovery_pending = False
            Plugin._clear_reconnect_state(self)
            self._stream_error = True
            self._last_error_message = (
                f"Stream could not recover after {self._reconnect_grace_seconds}s "
                f"(last reason: {reason})"
            )
            logger.error(
                f"[stream:{self._stream_session_id}] reconnect grace exceeded ({elapsed:.1f}s), giving up"
            )
            return False

        backoff_steps = [1, 2, 4, 8, 10]
        delay = force_delay if force_delay is not None else backoff_steps[min(self._reconnect_attempts, len(backoff_steps) - 1)]
        self._reconnect_attempts += 1
        self._reconnect_next_attempt_at = now + delay
        self._recovery_pending = True
        self._stream_error = False
        self._last_error_message = ""
        logger.warning(
            f"[stream:{self._stream_session_id}] scheduling reconnect attempt={self._reconnect_attempts} in {delay}s (reason: {reason})"
        )
        return True

    async def watchdog(self):
        logger.info("Watchdog started")
        while True:
            try:
                self._watchdog_tick += 1
                in_gm = in_gamemode()
                # For watchdog decisions, only treat an active gst process as "streaming".
                is_streaming = await Plugin.is_streaming(self, verbose=False, include_reconnect=False)
                
                # Stop streaming if we leave game mode
                if not in_gm and is_streaming:
                    logger.warn("Left gamemode but streaming was still running, stopping stream")
                    await Plugin.stop_streaming(self)
                    await Plugin.clear_rogue_gst_processes(self)
                
                if self._recovery_pending and not is_streaming:
                    now = time.time()
                    if now < self._reconnect_next_attempt_at:
                        await asyncio.sleep(1)
                        continue
                    logger.warning(
                        f"[stream:{self._stream_session_id}] recovery pending, restarting with backend={self._capture_backend_preference}"
                    )
                    self._recovery_pending = False
                    recovered = await Plugin.start_streaming(self)
                    if not recovered and self._reconnect_active:
                        Plugin._schedule_reconnect(self, "Reconnect attempt failed")
                    continue
                
                # Check for process crash/exit (is_streaming already handles this, 
                # but we also want to check stderr for connection errors)
                if self._streaming_process is not None:
                    # Periodically capture process health and stderr tail for postmortem diagnostics.
                    if self._watchdog_tick % 5 == 0:
                        try:
                            proc = psutil.Process(self._streaming_process.pid)
                            cpu_pct = proc.cpu_percent(interval=None)
                            rss_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
                            logger.info(
                                f"[stream:{self._stream_session_id}] health pid={proc.pid} cpu={cpu_pct:.1f}% rss={rss_mb}MB"
                            )
                        except Exception as proc_err:
                            logger.debug(f"[stream:{self._stream_session_id}] health sample failed: {proc_err}")

                    try:
                        if std_err_file_path.exists():
                            mtime = std_err_file_path.stat().st_mtime
                            if mtime > self._stderr_last_mtime:
                                self._stderr_last_mtime = mtime
                                tail = _tail_text(std_err_file_path, line_count=12)
                                if tail:
                                    logger.info(
                                        f"[stream:{self._stream_session_id}] stderr tail update:\n{tail}"
                                    )
                    except Exception as e:
                        logger.debug(f"[stream:{self._stream_session_id}] Error checking stderr tail: {e}")
                    
            except Exception as e:
                logger.exception(f"Watchdog exception! {str(e)}")

            # Restart streaming on sleep wake up to resolve issues
            wakeup_count = int(get_cmd_output("cat /sys/power/wakeup_count", log=False))
            prev_wakeup_count = await Plugin.get_wakeup_count(self)
            
            if wakeup_count > prev_wakeup_count + 1:
                if await Plugin.is_streaming(self, verbose=False, include_reconnect=False):
                    await asyncio.sleep(1)
                    logger.warn("Wakeup from sleep detected, restarting stream")
                    await Plugin.stop_streaming(self)
                    await Plugin.start_streaming(self)
                await Plugin.set_wakeup_count(self, wakeup_count)

            await asyncio.sleep(2)

    def _build_webcam_pipeline(self, out_w, out_h, fps):
        """Build the webcam capture branch + compositor pad properties for PiP.

        Returns {"padprops": str, "branch": str, "device": str} or None when the
        webcam is disabled, no device is available, or required elements are missing.
        """
        if not self._webcamEnabled:
            return None

        if not _gst_has_element("compositor"):
            logger.warning("Webcam overlay requested but 'compositor' element unavailable; streaming without webcam")
            return None
        if not _gst_has_element("v4l2src"):
            logger.warning("Webcam overlay requested but 'v4l2src' element unavailable; streaming without webcam")
            return None

        device = self._webcamDevice
        if not device:
            available = list_webcam_devices()
            if available:
                device = available[0]["path"]
        if not device or not os.path.exists(device):
            logger.warning(f"Webcam overlay requested but no capture device found (configured='{self._webcamDevice}'); streaming without webcam")
            return None

        xpos, ypos, ow, oh = compute_webcam_overlay(out_w, out_h, self._webcamSize, self._webcamPosition)
        wfps = max(1, min(int(self._webcamFramerate or 30), int(fps)))

        logger.info(
            f"[stream:{self._stream_session_id}] webcam overlay device={device} "
            f"pos={self._webcamPosition} size={self._webcamSize} "
            f"rect={ow}x{oh}+{xpos}+{ypos} fps={wfps}"
        )

        padprops = (
            f"sink_1::xpos={xpos} sink_1::ypos={ypos} "
            f"sink_1::width={ow} sink_1::height={oh} sink_1::zorder=1"
        )
        # Leaky queue so a slow/misbehaving webcam can't stall the compositor.
        branch = (
            f"v4l2src device={device} do-timestamp=true ! decodebin ! "
            f"videoconvert ! videoscale ! videorate ! "
            f"video/x-raw,width={ow},height={oh},framerate={wfps}/1 ! "
            f"queue max-size-buffers=8 leaky=downstream ! comp.sink_1"
        )
        return {"padprops": padprops, "branch": branch, "device": device}

    def _build_overlay_chain(self, out_w, out_h):
        """Return a ' ! '-joined chain of text/timer/logo overlay elements, or ''.

        Applied to the final composited frame (after webcam PiP), before encode.
        Each element is guarded by availability so a missing plugin degrades to a
        no-op instead of failing the whole stream.
        """
        parts = []
        if self._overlayTextEnabled and self._overlayText.strip() and _gst_has_element("textoverlay"):
            va, ha = _overlay_alignment(self._overlayTextPosition)
            px = _overlay_font_px(self._overlayTextSize, out_h)
            parts.append(
                f"textoverlay text={_gst_quote(self._overlayText.strip())} "
                f"font-desc='Sans Bold {px}' valignment={va} halignment={ha} "
                f"color=0xFFFFFFFF shaded-background=true"
            )
        if self._overlayTimerEnabled:
            va, ha = _overlay_alignment(self._overlayTimerPosition)
            px = _overlay_font_px("small", out_h)
            if self._overlayTimerMode == "clock" and _gst_has_element("clockoverlay"):
                parts.append(
                    f"clockoverlay time-format='%H:%M' font-desc='Sans Bold {px}' "
                    f"valignment={va} halignment={ha} shaded-background=true"
                )
            elif _gst_has_element("timeoverlay"):
                parts.append(
                    f"timeoverlay font-desc='Sans Bold {px}' "
                    f"valignment={va} halignment={ha} shaded-background=true"
                )
        if self._overlayLogoEnabled and _gst_has_element("gdkpixbufoverlay"):
            logo = os.path.join(decky_plugin.DECKY_PLUGIN_RUNTIME_DIR, "logo.png")
            if os.path.exists(logo):
                rx = 0 if self._overlayLogoPosition.endswith("left") else 1
                ry = 0 if self._overlayLogoPosition.startswith("top") else 1
                parts.append(f'gdkpixbufoverlay location="{logo}" relative-x={rx} relative-y={ry}')
            else:
                logger.warning(f"Logo overlay enabled but {logo} not found; skipping")
        return " ! ".join(parts)

    def _active_scene_card_text(self):
        """Return the full-screen text for the active scene card, or None if off."""
        card = self._sceneCardActive
        if not card:
            return None
        if card == "custom":
            return self._sceneCardCustomText.strip() or SCENE_CARDS["brb"]
        return SCENE_CARDS.get(card)

    def _recording_dir(self):
        base = os.path.join(decky_plugin.DECKY_USER_HOME, "Videos")
        if os.path.isdir(base):
            return os.path.join(base, "em-decky-streamer")
        return os.path.join(decky_plugin.DECKY_PLUGIN_RUNTIME_DIR, "recordings")

    async def start_streaming(self):
        """Start the RTMP streaming process"""
        try:
            logger.info("Starting stream")
            self._user_requested_stop = False
            self._recovery_pending = False
            
            # Clear any previous error state
            self._stream_error = False
            self._last_error_message = ""

            if await Plugin.is_streaming(self, include_reconnect=False):
                logger.info("Error: Already streaming")
                return False

            # Check for valid RTMP URL based on platform
            current_key = Plugin._current_stream_key(self)
            effective_url = build_rtmp_url(self._platform, self._customRtmpUrl, current_key)
            if not effective_url or not current_key:
                logger.error("No RTMP URL or stream key configured")
                return False

            await Plugin.clear_rogue_gst_processes(self)

            os.environ["XDG_RUNTIME_DIR"] = "/run/user/1000"
            os.environ["XDG_SESSION_TYPE"] = "wayland"
            os.environ["HOME"] = decky_plugin.DECKY_USER_HOME
            
            # Find the correct DISPLAY for gamescope
            # Gamescope typically creates :1 for the nested X server where games run
            # Check which displays are available
            display_check = get_cmd_output("ls /tmp/.X11-unix/ 2>/dev/null")
            logger.info(f"Available X displays: {display_check}")
            
            # Build list of displays to try - prefer :1 (game content) then :0 (Steam UI)
            displays_to_try = []
            if "X1" in display_check:
                displays_to_try.append(":1")
            if "X0" in display_check:
                displays_to_try.append(":0")
            if not displays_to_try:
                displays_to_try = [":0"]  # Default fallback
            
            logger.info(f"Will try displays in order: {displays_to_try}")
            
            # Use the first available display (prefer :1 for game content)
            display_to_use = displays_to_try[0]
            os.environ["DISPLAY"] = display_to_use
            logger.info(f"Using DISPLAY={display_to_use}")

            # Build the full RTMP URL
            rtmp_full_url = build_rtmp_url(self._platform, self._customRtmpUrl, current_key)
            self._stream_session_id = str(int(time.time()))
            safe_url = _sanitize_rtmp_url(rtmp_full_url)
            safe_custom = _sanitize_rtmp_url(self._customRtmpUrl)
            stream_config = {
                "platform": self._platform,
                "resolution": self._resolution,
                "fps": self._framerate,
                "video_kbps": self._videoBitrate,
                "audio_kbps": self._audioBitrate,
                "keyframe_interval": self._keyframeInterval,
                "bframes": self._bframes,
                "mic_enabled": self._micEnabled,
                "stream_key_len": len(current_key or ""),
                "custom_url": safe_custom,
                "effective_url": safe_url,
            }
            logger.info(
                f"[stream:{self._stream_session_id}] start config: {json.dumps(stream_config, sort_keys=True)}"
            )

            # Fail fast if rtmpsink (librtmp) is not available
            if not _check_rtmpsink_available():
                logger.error("rtmpsink not available (librtmp missing)")
                self._stream_error = True
                self._last_error_message = RTMP_MISSING_MESSAGE
                return False

            # Get video scaling
            scale_caps = get_video_scale_caps(self._resolution)
            
            # Video bitrate in bits/second for GStreamer
            video_bitrate_bps = self._videoBitrate * 1000

            capture_backend = self._capture_backend_preference
            logger.info(f"Using {capture_backend} for video capture")
            
            start_command = (
                "GST_VAAPI_ALL_DRIVERS=1 GST_PLUGIN_PATH={} gst-launch-1.0 -e -vvv".format(
                    str(GSTPLUGINSPATH)
                )
            )
            
            # Video pipeline using pipewiresrc (from working script)
            # Using rtmpsink instead of rtmp2sink, simpler vaapih264enc config
            
            requested_fps = self._framerate
            effective_fps = self._effective_fps_override or requested_fps
            if effective_fps != requested_fps:
                logger.warning(
                    f"[stream:{self._stream_session_id}] Using recovery framerate {effective_fps}fps (requested {requested_fps}fps)"
                )

            encoder = "vaapih264enc"
            encoder_opts = f"bitrate={self._videoBitrate}"
            if self._keyframeInterval > 0:
                encoder_opts += f" keyframe-period={self._keyframeInterval}"
            if self._bframes > 0:
                encoder_opts += f" max-bframes={self._bframes}"

            # After repeated RTMP disconnects, switch to software encoder for safer timestamps.
            if self._force_software_encoder or not _gst_has_element("vaapih264enc"):
                encoder = "x264enc" if _gst_has_element("x264enc") else "vaapih264enc"
                if encoder == "x264enc":
                    keyint = self._keyframeInterval if self._keyframeInterval > 0 else effective_fps
                    encoder_opts = (
                        f"bitrate={self._videoBitrate} tune=zerolatency speed-preset=veryfast "
                        f"key-int-max={max(1, keyint)} bframes=0"
                    )

            logger.info(
                f"[stream:{self._stream_session_id}] encoder={encoder} options={encoder_opts}"
            )
            logger.info(f"Framerate: {effective_fps} fps")

            # Build framerate caps
            framerate_caps = f"video/x-raw,framerate={effective_fps}/1"
            
            video_source = "pipewiresrc do-timestamp=true"
            if capture_backend == "ximagesrc":
                video_source = "ximagesrc use-damage=0 show-pointer=false do-timestamp=true"

            # Determine output resolution (for overlay/webcam geometry and scene-card caps).
            if scale_caps:
                _preset = RESOLUTION_PRESETS.get(self._resolution, RESOLUTION_PRESETS["720p"])
                out_w, out_h = _preset["width"], _preset["height"]
            else:
                _res = detect_display_resolution()
                out_w, out_h = _res["width"], _res["height"]

            # Optional local recording (MKV, resilient to abrupt stop). Shares the single
            # hardware encode via a tee; audio is teed too (in the audio section below).
            self._recordFilePath = ""
            recording_path = ""
            if self._recordEnabled:
                recdir = Plugin._recording_dir(self)
                try:
                    os.makedirs(recdir, exist_ok=True)
                    recording_path = os.path.join(recdir, f"em-stream-{self._stream_session_id}.mkv")
                    self._recordFilePath = recording_path
                    logger.info(f"[stream:{self._stream_session_id}] recording to {recording_path}")
                except Exception as rec_err:
                    logger.warning(f"Could not prepare recording dir {recdir}: {rec_err}")
                    recording_path = ""

            ts_elem = "h264timestamper ! " if _gst_has_element("h264timestamper") else ""
            flv = (
                f"flvmux name=mux streamable=true "
                f"{'enforce-increasing-timestamps=true ' if _gst_element_has_property('flvmux', 'enforce-increasing-timestamps') else ''}"
                f"{'skip-backwards-streams=true ' if _gst_element_has_property('flvmux', 'skip-backwards-streams') else ''}"
                f"! rtmpsink location=\"{rtmp_full_url}\" sync=false async=false"
            )
            if recording_path:
                # Tee encoded H264: one branch to RTMP, one to the recording muxer.
                sink_chain = (
                    f"{encoder} {encoder_opts} ! h264parse config-interval=1 ! tee name=vtee "
                    f"vtee. ! queue max-size-buffers=120 max-size-bytes=0 max-size-time=0 ! {ts_elem}{flv} "
                    f"vtee. ! queue max-size-buffers=400 max-size-bytes=0 max-size-time=0 leaky=downstream ! "
                    f"matroskamux name=recmux ! filesink location=\"{recording_path}\" sync=false"
                )
            else:
                sink_chain = (
                    f"{encoder} {encoder_opts} ! h264parse config-interval=1 ! "
                    f"queue max-size-buffers=120 max-size-bytes=0 max-size-time=0 ! {ts_elem}{flv}"
                )

            game_queue = "queue max-size-buffers=120 max-size-bytes=0 max-size-time=0"

            # Source: normal game capture, or a full-screen scene card when active.
            scene_text = Plugin._active_scene_card_text(self)
            if scene_text is not None:
                card_caps = (
                    f"{scale_caps},framerate={effective_fps}/1" if scale_caps
                    else f"video/x-raw,width={out_w},height={out_h},framerate={effective_fps}/1"
                )
                card_px = max(24, int(out_h * 0.09))
                source_segment = (
                    f"videotestsrc is-live=true pattern=solid-color foreground-color=0xFF101418 ! "
                    f"videoconvert ! {card_caps} ! "
                    f"textoverlay text={_gst_quote(scene_text)} font-desc='Sans Bold {card_px}' "
                    f"valignment=center halignment=center color=0xFFFFFFFF"
                )
                logger.info(f"[stream:{self._stream_session_id}] scene card active: {self._sceneCardActive}")
            elif scale_caps:
                source_segment = (
                    f"{video_source} ! "
                    f"videoconvert ! videoscale ! videorate ! {scale_caps},framerate={effective_fps}/1"
                )
            else:
                source_segment = (
                    f"{video_source} ! videoconvert ! videorate ! {framerate_caps}"
                )

            # Text/timer/logo overlays applied to the final composited frame.
            overlay_chain = Plugin._build_overlay_chain(self, out_w, out_h)
            overlay_seg = f"{overlay_chain} ! " if overlay_chain else ""

            webcam = Plugin._build_webcam_pipeline(self, out_w, out_h, effective_fps)

            if webcam:
                # Picture-in-picture: composite the webcam over the source feed, then overlays.
                video_pipeline = (
                    f"compositor name=comp background=black {webcam['padprops']} ! "
                    f"video/x-raw,framerate={effective_fps}/1 ! videoconvert ! "
                    f"{overlay_seg}{game_queue} ! {sink_chain} "
                    f"{source_segment} ! {game_queue} ! comp.sink_0 "
                    f"{webcam['branch']}"
                )
            else:
                video_pipeline = f"{source_segment} ! {overlay_seg}{game_queue} ! {sink_chain}"

            cmd = f"{start_command} {video_pipeline}"

            # Setup audio sink
            env = os.environ.copy()
            env.pop('LD_LIBRARY_PATH', None)
            env.pop('LD_PRELOAD', None)
            deckyStreamingSinkExists = subprocess.run(
                f"pactl list sinks | grep '{self._deckySinkModuleName}'", 
                shell=True, env=env
            ).returncode == 0

            if deckyStreamingSinkExists:
                logger.info(f"{self._deckySinkModuleName} already exists, rebuilding sink for safety")
                await Plugin.cleanup_decky_pa_sink(self)

            await Plugin.create_decky_pa_sink(self)

            # Audio pipeline - AAC encoded for RTMP (teed to the recording muxer if recording).
            audio_bitrate_bps = self._audioBitrate * 1000
            # A decouple queue after pulsesrc absorbs brief downstream stalls (network/disk/
            # GPU) so they don't backpressure the live capture and corrupt audio.
            audio_encoded = (
                f' pulsesrc device="{self._deckySinkModuleName}.monitor" ! '
                f'audio/x-raw,channels=2 ! '
                f'queue max-size-buffers=0 max-size-bytes=0 max-size-time=2000000000 ! '
                f'audioconvert ! '
                f'avenc_aac bitrate={audio_bitrate_bps} ! '
            )
            if recording_path:
                cmd = (
                    cmd + audio_encoded
                    + 'tee name=atee '
                    + 'atee. ! queue ! mux. '
                    + 'atee. ! queue leaky=downstream ! recmux.'
                )
            else:
                cmd = cmd + audio_encoded + 'queue ! mux.'

            # Start the streaming process (use plugin bin for LD_LIBRARY_PATH so bundled librtmp is found)
            # start_new_session=True so we can kill the whole process group on timeout (shell + gst-launch)
            redacted_cmd = cmd.replace(rtmp_full_url, f"{safe_url['raw']}/<redacted-key>")
            logger.info(f"[stream:{self._stream_session_id}] Command: {redacted_cmd}")
            env = _streaming_env()
            logger.info(
                f"[stream:{self._stream_session_id}] env summary: LD_LIBRARY_PATH={env.get('LD_LIBRARY_PATH','')} GST_PLUGIN_PATH={env.get('GST_PLUGIN_PATH','')}"
            )
            self._streaming_process = subprocess.Popen(
                cmd, shell=True, stdout=std_out_file, stderr=std_err_file, env=env,
                start_new_session=True,
            )
            logger.info(
                f"[stream:{self._stream_session_id}] gst subprocess spawned pid={self._streaming_process.pid}"
            )
            
            # Wait a moment and check if process is still running
            await asyncio.sleep(1)
            # Process may have exited already; another task (e.g. status poll) may have set _streaming_process to None
            proc = self._streaming_process
            if proc is None:
                # Already cleared by another task (process exited quickly)
                logger.error("GStreamer process exited before startup check")
                self._stream_error = True
                try:
                    std_err_file.flush()
                    with open(std_err_file_path, 'r') as f:
                        stderr_content = f.read()
                        self._last_error_message = self._friendly_error_from_stderr(stderr_content)
                        if stderr_content and not self._last_error_message:
                            logger.error(f"GStreamer stderr: {stderr_content[:2000]}")
                except Exception as read_err:
                    self._last_error_message = "Stream ended unexpectedly (see decky-streamer-std-err.log)"
                    logger.error(f"Could not read stderr: {read_err}")
                logger.error(
                    f"[stream:{self._stream_session_id}] startup failure stderr tail:\n{_tail_text(std_err_file_path)}"
                )
                await Plugin.cleanup_decky_pa_sink(self)
                return False
            if proc.poll() is not None:
                # Process exited immediately - something went wrong
                exit_code = proc.returncode
                logger.error(f"GStreamer exited immediately with code {exit_code}")
                self._stream_error = True
                try:
                    std_err_file.flush()
                    with open(std_err_file_path, 'r') as f:
                        stderr_content = f.read()
                        _parse_err = getattr(Plugin, "_friendly_error_from_stderr")
                        self._last_error_message = _parse_err(stderr_content) or f"Stream ended unexpectedly (exit code: {exit_code})"
                        if stderr_content:
                            logger.error(f"GStreamer stderr: {stderr_content[:2000]}")
                except Exception as read_err:
                    self._last_error_message = f"Stream ended unexpectedly (exit code: {exit_code})"
                    logger.error(f"Could not read stderr: {read_err}")
                logger.error(
                    f"[stream:{self._stream_session_id}] immediate exit stderr tail:\n{_tail_text(std_err_file_path)}"
                )
                self._streaming_process = None
                await Plugin.cleanup_decky_pa_sink(self)
                return False
            
            self._stream_start_time = time.time()
            self._recovery_attempts = 0
            Plugin._clear_reconnect_state(self)
            logger.info("Streaming started!")
            return True
            
        except Exception as e:
            logger.error(f"Exception in start_streaming: {str(e)}")
            logger.error(traceback.format_exc())
            await Plugin.stop_streaming(self)
            return False

    async def stop_streaming(self):
        """Stop the streaming process"""
        logger.info("Stopping stream")
        self._user_requested_stop = True
        self._recovery_pending = False
        if self._streaming_process is None and self._reconnect_active:
            logger.info("Cancelling active reconnect loop")
            Plugin._clear_reconnect_state(self)
            self._stream_start_time = None
            self._rtmp_disconnect_streak = 0
            self._last_rtmp_disconnect_at = 0.0
            self._force_software_encoder = False
            self._effective_fps_override = 0
            return
        if await Plugin.is_streaming(self) == False:
            logger.info("Error: No streaming process to stop")
            return
            
        logger.info("Sending SIGINT")
        proc = self._streaming_process
        self._streaming_process = None
        self._stream_start_time = None
        self._rtmp_disconnect_streak = 0
        self._last_rtmp_disconnect_at = 0.0
        self._force_software_encoder = False
        self._effective_fps_override = 0
        proc.send_signal(signal.SIGINT)
        logger.info("SIGINT sent. Waiting...")
        
        try:
            proc.wait(timeout=10)
        except (subprocess.TimeoutExpired, Exception):
            logger.warn("Could not interrupt gstreamer, killing instead")
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except (subprocess.TimeoutExpired, Exception):
                try:
                    pgid = os.getpgid(proc.pid)
                    os.killpg(pgid, signal.SIGKILL)
                except (ProcessLookupError, OSError):
                    pass
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
            await Plugin.clear_rogue_gst_processes(self)
            # Allow PipeWire/VAAPI to release resources after hard kill
            await asyncio.sleep(1)
        logger.info("Waiting finished. Streaming stopped!")
        await Plugin.cleanup_decky_pa_sink(self)
        return

    async def is_streaming(self, verbose=False, include_reconnect=True):
        """Check if currently streaming"""
        if self._streaming_process is None:
            # Keep UI in LIVE state while reconnect loop is active.
            if include_reconnect and self._reconnect_active:
                return True
            return False
        
        # Check if process is actually still running
        poll_result = self._streaming_process.poll()
        if poll_result is not None:
            # Process has exited
            exit_code = poll_result
            if exit_code != 0:
                logger.warning(
                    f"[stream:{self._stream_session_id}] Streaming process exited with code {exit_code}"
                )
                stderr_tail = _tail_text(std_err_file_path)
                logger.error(
                    f"[stream:{self._stream_session_id}] exit stderr tail:\n{stderr_tail}"
                )
                logger.info(
                    f"[stream:{self._stream_session_id}] exit stdout tail:\n{_tail_text(std_out_file_path, line_count=20)}"
                )
                if not self._user_requested_stop and exit_code == -13:
                    now = time.time()
                    if now - self._last_rtmp_disconnect_at <= 90:
                        self._rtmp_disconnect_streak += 1
                    else:
                        self._rtmp_disconnect_streak = 1
                    self._last_rtmp_disconnect_at = now

                    if self._rtmp_disconnect_streak >= 3:
                        if not self._force_software_encoder:
                            logger.warning(
                                f"[stream:{self._stream_session_id}] repeated RTMP disconnects; enabling software encoder fallback"
                            )
                        self._force_software_encoder = True
                        if self._framerate > 30:
                            self._effective_fps_override = 30

                    if not Plugin._schedule_reconnect(self, "RTMP sink disconnected (SIGPIPE)"):
                        self._last_error_message = "Stream ended after repeated RTMP disconnects"
                elif (
                    not self._user_requested_stop
                    and _is_pipewire_stream_error(stderr_tail)
                    and self._recovery_attempts < 2
                ):
                    self._capture_backend_preference = "ximagesrc"
                    self._recovery_attempts += 1
                    if not Plugin._schedule_reconnect(self, "PipeWire capture failure", force_delay=1):
                        self._last_error_message = "Stream ended after repeated capture failures"
                else:
                    self._stream_error = True
                    self._last_error_message = f"Stream ended unexpectedly (exit code: {exit_code})"
            
            # Clean up
            self._streaming_process = None
            self._stream_start_time = None
            await Plugin.cleanup_decky_pa_sink(self)
            return False
        
        return True

    async def get_stream_status(self):
        """Get detailed stream status including any errors"""
        is_active = await Plugin.is_streaming(self)
        return {
            "streaming": is_active,
            "error": self._stream_error,
            "error_message": self._last_error_message,
            "duration": await Plugin.get_stream_duration(self) if is_active else 0
        }

    async def clear_stream_error(self):
        """Clear stream error state"""
        self._stream_error = False
        self._last_error_message = ""

    async def get_stream_duration(self):
        """Get how long the current stream has been running"""
        if self._stream_start_time is None:
            return 0
        return int(time.time() - self._stream_start_time)

    # Audio sink management
    async def create_decky_pa_sink(self):
        logger.debug("Creating audio pipeline")
        audio_device_output = get_cmd_output("pactl get-default-sink", log=False)

        get_cmd_output(f"pactl load-module module-null-sink sink_name={self._deckySinkModuleName}")
        # Fixed latency stabilizes the cross-clock bridge (device monitor -> null sink),
        # reducing drift-correction artifacts over long streams.
        get_cmd_output(f"pactl load-module module-loopback source={audio_device_output}.monitor sink={self._deckySinkModuleName} latency_msec=200")

        if await Plugin.is_mic_enabled(self):
            await Plugin.attach_mic(self)

    async def cleanup_decky_pa_sink(self):
        unload_pa_modules("Echo-Cancelled")
        unload_pa_modules(f"{self._deckySinkModuleName}")

    # Microphone management
    async def get_default_mic(self):
        return get_cmd_output("pactl get-default-source")

    async def is_mic_enabled(self):
        return self._micEnabled

    async def is_mic_attached(self):
        env = os.environ.copy()
        env.pop('LD_LIBRARY_PATH', None)
        env.pop('LD_PRELOAD', None)
        is_attached = subprocess.run("pactl list modules | grep 'Echo-Cancelled'", shell=True, env=env).returncode == 0
        return is_attached

    async def attach_mic(self):
        logger.debug(f"Attaching Microphone {self._echoCancelledMicName}")

        if self._micSource == "NA":
            self._micSource = await Plugin.get_default_mic(self)

        if await Plugin.enhanced_noise_binary_exists(self):
            get_cmd_output(f"pactl load-module module-null-sink sink_name={self._echoCancelledMicName} rate=48000")
            get_cmd_output(f"pactl load-module module-ladspa-sink sink_name={self._echoCancelledMicName}_raw_in sink_master={self._echoCancelledMicName} label=noise_suppressor_mono plugin={self._optional_denoise_binary_path} control={self._noiseReductionPercent},20,0,0,0")
            get_cmd_output(f"pactl load-module module-loopback source={self._micSource} sink={self._echoCancelledMicName}_raw_in channels=1 source_dont_move=true sink_dont_move=true")
            get_cmd_output(f"pactl set-source-volume {self._echoCancelledMicName}.monitor {self._micGain}db")
            get_cmd_output(f"pactl load-module module-loopback source={self._echoCancelledMicName}.monitor sink={self._deckySinkModuleName}")
        else:
            audio_device_output = get_cmd_output("pactl get-default-sink")
            get_cmd_output(f"pactl load-module module-echo-cancel use_master_format=1 source_master={self._micSource} sink_master={audio_device_output} source_name={self._echoCancelledMicName} sink_name={self._echoCancelledAudioName} aec_method='webrtc' aec_args='analog_gain_control=0 digital_gain_control=1'")
            get_cmd_output(f"pactl set-source-volume Echo-Cancelled-Mic {self._micGain}db")
            get_cmd_output(f"pactl load-module module-loopback source={self._echoCancelledMicName} sink={self._deckySinkModuleName}")
            get_cmd_output(f"pactl load-module module-loopback source={self._echoCancelledAudioName}.monitor sink={self._deckySinkModuleName}")

    async def detach_mic(self):
        logger.debug(f"Detaching Microphone {self._echoCancelledMicName}")
        unload_pa_modules("Echo-Cancelled")

    async def enable_microphone(self):
        logger.debug("Enable microphone")
        if await Plugin.is_streaming(self):
            if not await Plugin.is_mic_attached(self):
                await Plugin.attach_mic(self)
        self._micEnabled = True
        await Plugin.saveConfig(self)

    async def disable_microphone(self):
        logger.debug("Disable microphone")
        if await Plugin.is_streaming(self):
            if await Plugin.is_mic_attached(self):
                await Plugin.detach_mic(self)
        self._micEnabled = False
        await Plugin.saveConfig(self)

    async def get_mic_gain(self):
        return self._micGain

    async def update_mic_gain(self, new_gain: float):
        self._micGain = float(new_gain)
        if await Plugin.is_streaming(self):
            if await Plugin.is_mic_attached(self):
                get_cmd_output(f"pactl set-source-volume Echo-Cancelled-Mic {self._micGain}db")
        await Plugin.saveConfig(self)

    async def enhanced_noise_binary_exists(self):
        # Check bundled path first, then legacy user-data path
        if os.path.exists(self._bundled_denoise_binary_path):
            self._optional_denoise_binary_path = self._bundled_denoise_binary_path
            return True
        if os.path.exists(self._legacy_denoise_binary_path):
            self._optional_denoise_binary_path = self._legacy_denoise_binary_path
            return True
        return False

    async def get_noise_reduction_percent(self):
        return self._noiseReductionPercent

    async def update_noise_reduction_percent(self, new_percent: int):
        self._noiseReductionPercent = int(new_percent)
        if await Plugin.is_streaming(self):
            if await Plugin.is_mic_enabled(self):
                await Plugin.detach_mic(self)
                await Plugin.attach_mic(self)
        await Plugin.saveConfig(self)

    async def get_mic_source(self):
        return self._micSource

    async def get_mic_sources(self):
        import json
        raw_sources = get_cmd_output("pactl list short sources | awk '{print $2}'", log=False).split("\n")
        default_source = await Plugin.get_default_mic(self)
        sources_json = [{"data": f"{default_source}", "label": "Default Mic"}]
        for source in raw_sources:
            if "Echo" not in source and "monitor" not in source and "Decky" not in source and source != default_source:
                sources_json.append({"data": source, "label": source})
        return json.dumps(sources_json)

    async def set_mic_source(self, new_mic_source: str):
        logger.debug(f"Setting mic source: {new_mic_source}")
        self._micSource = new_mic_source
        if await Plugin.is_streaming(self):
            if await Plugin.is_mic_enabled(self):
                await Plugin.detach_mic(self)
                await Plugin.attach_mic(self)

    # RTMP Settings
    async def get_platform(self):
        return self._platform

    async def set_platform(self, platform: str):
        logger.debug(f"Setting platform: {platform}")
        self._platform = platform
        await Plugin.saveConfig(self)

    async def get_rtmp_url(self):
        """Get the effective RTMP URL based on platform"""
        if self._platform == "custom":
            return self._customRtmpUrl
        return self._platform_urls.get(self._platform, "")

    async def set_rtmp_url(self, rtmp_url: str):
        # This is used when switching platforms to update the effective URL
        if self._platform == "custom":
            self._customRtmpUrl = rtmp_url
        await Plugin.saveConfig(self)

    async def get_custom_rtmp_url(self):
        return self._customRtmpUrl

    async def set_custom_rtmp_url(self, rtmp_url: str):
        self._customRtmpUrl = rtmp_url
        await Plugin.saveConfig(self)

    def _current_stream_key(self):
        """Return the stream key stored for the currently selected platform."""
        return self._streamKeys.get(self._platform, "")

    async def get_stream_key(self, reveal: bool = False):
        """Return the current platform's key. Masked unless reveal=True."""
        key = self._streamKeys.get(self._platform, "")
        if reveal:
            return key
        return "*" * 8 if key else ""

    async def set_stream_key(self, stream_key: str):
        self._streamKeys[self._platform] = stream_key
        await Plugin.saveConfig(self)

    def _stream_keys_path(self):
        return os.path.join(decky_plugin.DECKY_PLUGIN_RUNTIME_DIR, "stream_keys.json")

    async def ensure_stream_keys_template(self):
        """Create a ready-to-edit stream_keys.json template on first run.

        Never overwrites an existing file. Returns the path either way.
        """
        path = Plugin._stream_keys_path(self)
        if os.path.exists(path):
            return path
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            template = {
                "_comment": (
                    "Fill in the stream keys you use, then tap 'Import Keys From File' "
                    "in EM Decky Streamer. Delete platforms you don't need. Blank values are ignored."
                ),
                "twitch": "",
                "youtube": "",
                "kick": "",
                "facebook": "",
                "custom": "",
                "custom_rtmp_url": "",
            }
            with open(path, "w") as f:
                json.dump(template, f, indent=2)
            logger.info(f"Created stream keys template at {path}")
        except Exception as e:
            logger.warning(f"Could not create stream keys template: {e}")
        return path

    async def import_keys_from_file(self):
        """Import per-platform stream keys from a user-editable JSON file.

        File: <DECKY_PLUGIN_RUNTIME_DIR>/stream_keys.json
        Accepts either a flat object {"twitch": "...", ...} or a wrapper
        {"stream_keys": {...}, "custom_rtmp_url": "..."}.
        """
        path = Plugin._stream_keys_path(self)
        result = {"ok": False, "imported": [], "message": "", "path": path}

        if not os.path.exists(path):
            result["message"] = f"No file found. Create {path} with your keys."
            return json.dumps(result)
        try:
            with open(path) as f:
                payload = json.load(f)
        except Exception as e:
            result["message"] = f"Could not read/parse file: {e}"
            return json.dumps(result)

        if not isinstance(payload, dict):
            result["message"] = "File must be a JSON object of platform -> key."
            return json.dumps(result)

        keys = payload.get("stream_keys", payload)
        if not isinstance(keys, dict):
            result["message"] = "'stream_keys' must be a JSON object of platform -> key."
            return json.dumps(result)

        valid_platforms = set(PLATFORM_URLS.keys())
        imported = []
        for platform, key in keys.items():
            if platform in valid_platforms and isinstance(key, str) and key.strip():
                self._streamKeys[platform] = key.strip()
                imported.append(platform)

        custom_url = payload.get("custom_rtmp_url")
        custom_set = isinstance(custom_url, str) and bool(custom_url.strip())
        if custom_set:
            self._customRtmpUrl = custom_url.strip()

        if imported or custom_set:
            await Plugin.saveConfig(self)
            result["ok"] = True
            result["imported"] = imported
            result["message"] = (
                f"Imported keys for: {', '.join(imported)}" if imported
                else "Imported custom RTMP URL"
            )
        else:
            result["message"] = "No valid platform keys found in file."
        return json.dumps(result)

    async def get_video_bitrate(self):
        return self._videoBitrate

    async def set_video_bitrate(self, bitrate: int):
        self._videoBitrate = int(bitrate)
        await Plugin.saveConfig(self)

    async def get_audio_bitrate(self):
        return self._audioBitrate

    async def set_audio_bitrate(self, bitrate: int):
        self._audioBitrate = int(bitrate)
        await Plugin.saveConfig(self)

    async def get_resolution(self):
        return self._resolution

    async def set_resolution(self, resolution: str):
        self._resolution = resolution
        await Plugin.saveConfig(self)

    async def get_detected_resolution(self):
        """Get the current display resolution"""
        res = detect_display_resolution()
        return f"{res['width']}x{res['height']}"

    async def get_framerate(self):
        return self._framerate

    async def set_framerate(self, framerate: int):
        self._framerate = int(framerate)
        await Plugin.saveConfig(self)

    async def get_keyframe_interval(self):
        return self._keyframeInterval

    async def set_keyframe_interval(self, interval: int):
        self._keyframeInterval = int(interval)
        await Plugin.saveConfig(self)

    async def get_bframes(self):
        return self._bframes

    async def set_bframes(self, bframes: int):
        self._bframes = int(bframes)
        await Plugin.saveConfig(self)

    # Webcam / picture-in-picture overlay
    async def is_webcam_enabled(self):
        return self._webcamEnabled

    async def set_webcam_enabled(self, enabled: bool):
        logger.debug(f"Setting webcam enabled: {enabled}")
        self._webcamEnabled = bool(enabled)
        await Plugin.saveConfig(self)

    async def get_webcam_devices(self):
        """Return JSON list of available webcams as [{data: path, label: name}]."""
        devices = list_webcam_devices()
        options = [{"data": "", "label": "Auto (first detected)"}]
        for dev in devices:
            options.append({"data": dev["path"], "label": dev["name"]})
        return json.dumps(options)

    async def get_webcam_device(self):
        return self._webcamDevice

    async def set_webcam_device(self, device: str):
        self._webcamDevice = device or ""
        await Plugin.saveConfig(self)

    async def get_webcam_position(self):
        return self._webcamPosition

    async def set_webcam_position(self, position: str):
        if position in WEBCAM_POSITIONS:
            self._webcamPosition = position
            await Plugin.saveConfig(self)

    async def get_webcam_size(self):
        return self._webcamSize

    async def set_webcam_size(self, size: str):
        if size in WEBCAM_SIZE_FRACTIONS:
            self._webcamSize = size
            await Plugin.saveConfig(self)

    # Text / timer / logo overlays
    async def get_overlay_settings(self):
        return json.dumps({
            "text_enabled": self._overlayTextEnabled,
            "text": self._overlayText,
            "text_position": self._overlayTextPosition,
            "text_size": self._overlayTextSize,
            "timer_enabled": self._overlayTimerEnabled,
            "timer_mode": self._overlayTimerMode,
            "timer_position": self._overlayTimerPosition,
            "logo_enabled": self._overlayLogoEnabled,
            "logo_position": self._overlayLogoPosition,
            "logo_present": os.path.exists(os.path.join(decky_plugin.DECKY_PLUGIN_RUNTIME_DIR, "logo.png")),
        })

    async def set_overlay_text_enabled(self, enabled: bool):
        self._overlayTextEnabled = bool(enabled)
        await Plugin.saveConfig(self)

    async def set_overlay_text(self, text: str):
        self._overlayText = text or ""
        await Plugin.saveConfig(self)

    async def set_overlay_text_position(self, position: str):
        if position in WEBCAM_POSITIONS:
            self._overlayTextPosition = position
            await Plugin.saveConfig(self)

    async def set_overlay_text_size(self, size: str):
        if size in _OVERLAY_FONT_FRACTIONS:
            self._overlayTextSize = size
            await Plugin.saveConfig(self)

    async def set_overlay_timer_enabled(self, enabled: bool):
        self._overlayTimerEnabled = bool(enabled)
        await Plugin.saveConfig(self)

    async def set_overlay_timer_mode(self, mode: str):
        if mode in ("elapsed", "clock"):
            self._overlayTimerMode = mode
            await Plugin.saveConfig(self)

    async def set_overlay_timer_position(self, position: str):
        if position in WEBCAM_POSITIONS:
            self._overlayTimerPosition = position
            await Plugin.saveConfig(self)

    async def set_overlay_logo_enabled(self, enabled: bool):
        self._overlayLogoEnabled = bool(enabled)
        await Plugin.saveConfig(self)

    async def set_overlay_logo_position(self, position: str):
        if position in WEBCAM_POSITIONS:
            self._overlayLogoPosition = position
            await Plugin.saveConfig(self)

    # Local recording
    async def is_recording_enabled(self):
        return self._recordEnabled

    async def set_recording_enabled(self, enabled: bool):
        self._recordEnabled = bool(enabled)
        await Plugin.saveConfig(self)

    async def get_recording_status(self):
        active = bool(self._recordEnabled and self._streaming_process is not None and self._recordFilePath)
        return json.dumps({
            "enabled": self._recordEnabled,
            "active": active,
            "path": self._recordFilePath,
            "dir": Plugin._recording_dir(self),
        })

    # Scene cards
    async def get_scene_card(self):
        return self._sceneCardActive

    async def get_scene_card_custom_text(self):
        return self._sceneCardCustomText

    async def set_scene_card_custom_text(self, text: str):
        self._sceneCardCustomText = text or ""
        await Plugin.saveConfig(self)

    async def set_scene_card(self, card: str):
        """Set the active scene card ("" = off) and restart the stream to apply it."""
        if card and card != "custom" and card not in SCENE_CARDS:
            return False
        self._sceneCardActive = card or ""
        await Plugin.saveConfig(self)
        # Apply live by restarting the pipeline (brief RTMP reconnect).
        if await Plugin.is_streaming(self, include_reconnect=False):
            logger.info(f"Applying scene card '{self._sceneCardActive or 'off'}' via stream restart")
            await Plugin.stop_streaming(self)
            await Plugin.start_streaming(self)
        return True

    # ---- Self-update (pull latest build from the bucket) ----
    def _build_info(self):
        """Read build_info.json baked into the installed plugin (version/commit/url)."""
        try:
            with open(os.path.join(decky_plugin.DECKY_PLUGIN_DIR, "build_info.json")) as f:
                return json.load(f)
        except Exception:
            return {}

    def _effective_update_base_url(self):
        url = (self._updateBaseUrl or Plugin._build_info(self).get("update_base_url", "") or "").strip()
        return url.rstrip("/")

    async def get_update_base_url(self):
        return Plugin._effective_update_base_url(self)

    async def set_update_base_url(self, url: str):
        self._updateBaseUrl = (url or "").strip()
        await Plugin.saveConfig(self)

    async def get_update_info(self):
        """Compare the installed build against the published version.json."""
        bi = Plugin._build_info(self)
        info = {
            "configured": False,
            "base_url": "",
            "current_version": bi.get("version") or decky_plugin.DECKY_PLUGIN_VERSION,
            "current_commit": bi.get("commit", ""),
            "latest_version": "",
            "latest_commit": "",
            "built_at": "",
            "update_available": False,
            "error": "",
        }
        base = Plugin._effective_update_base_url(self)
        if not base:
            info["error"] = "No update URL configured"
            return json.dumps(info)
        info["configured"] = True
        info["base_url"] = base
        try:
            req = urllib.request.Request(
                f"{base}/version.json", headers={"Cache-Control": "no-cache"}
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                remote = json.loads(r.read().decode("utf-8"))
            info["latest_version"] = remote.get("version", "")
            info["latest_commit"] = remote.get("commit", "")
            info["built_at"] = remote.get("built_at", "")
            if info["latest_commit"]:
                info["update_available"] = info["latest_commit"] != info["current_commit"]
        except Exception as e:
            info["error"] = f"Could not check for updates: {e}"
        return json.dumps(info)

    async def update_plugin(self):
        """Download the latest zip and stage it over the installed plugin dir."""
        result = {"ok": False, "message": "", "version": ""}
        if await Plugin.is_streaming(self):
            result["message"] = "Stop the stream before updating"
            return json.dumps(result)
        base = Plugin._effective_update_base_url(self)
        if not base:
            result["message"] = "No update URL configured"
            return json.dumps(result)

        plugin_dir = decky_plugin.DECKY_PLUGIN_DIR
        tmp = tempfile.mkdtemp(prefix="emds-update-")
        try:
            zip_path = os.path.join(tmp, "plugin.zip")
            logger.info(f"Downloading update from {base}/em-decky-streamer.zip")
            urllib.request.urlretrieve(f"{base}/em-decky-streamer.zip", zip_path)
            extract_root = os.path.join(tmp, "extract")
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(extract_root)

            # Locate the plugin root inside the zip (expected: em-decky-streamer/).
            src = os.path.join(extract_root, "em-decky-streamer")
            if not os.path.isdir(src):
                subdirs = [
                    os.path.join(extract_root, d)
                    for d in os.listdir(extract_root)
                    if os.path.isdir(os.path.join(extract_root, d))
                ]
                src = subdirs[0] if subdirs else extract_root
            if not os.path.exists(os.path.join(src, "main.py")):
                result["message"] = "Downloaded archive is not a valid plugin build"
                return json.dumps(result)

            try:
                with open(os.path.join(src, "build_info.json")) as f:
                    result["version"] = json.load(f).get("version", "")
            except Exception:
                pass

            # Overwrite the installed files. Replacing running .py files is safe on
            # Linux; the new code is picked up on reload/restart.
            for name in os.listdir(src):
                s = os.path.join(src, name)
                d = os.path.join(plugin_dir, name)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    shutil.copy2(s, d)

            result["ok"] = True
            result["message"] = "Update installed"
            logger.info(f"Staged update {result['version']} into {plugin_dir}")
        except Exception as e:
            result["message"] = f"Update failed: {e}"
            logger.exception("update_plugin failed")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return json.dumps(result)

    async def request_restart(self):
        """Best-effort Decky restart to load a staged update (detached, returns first)."""
        cmd = "sleep 1; systemctl restart plugin_loader.service"
        if os.geteuid() != 0:
            cmd = "sleep 1; sudo -n systemctl restart plugin_loader.service"
        try:
            subprocess.Popen(cmd, shell=True, start_new_session=True)
            return True
        except Exception as e:
            logger.warning(f"request_restart failed: {e}")
            return False

    # Config management
    async def loadConfig(self):
        logger.debug("Loading settings")
        self._settings = SettingsManager(name="decky-streamer-settings", settings_directory=settingsDir)
        self._settings.read()

        self._platform = self._settings.getSetting("platform", "twitch")
        self._customRtmpUrl = self._settings.getSetting("custom_rtmp_url", "")
        # Per-platform keys; migrate legacy single "stream_key" to the saved platform.
        stream_keys = self._settings.getSetting("stream_keys", None)
        if not isinstance(stream_keys, dict):
            stream_keys = {}
            legacy_key = self._settings.getSetting("stream_key", "")
            if legacy_key:
                stream_keys[self._platform] = legacy_key
                logger.info(f"Migrated legacy stream key to platform '{self._platform}'")
        self._streamKeys = dict(stream_keys)
        # Drop the legacy flat key so it is not left behind in plaintext.
        self._settings.settings.pop("stream_key", None)
        self._videoBitrate = self._settings.getSetting("video_bitrate", 4500)
        self._audioBitrate = self._settings.getSetting("audio_bitrate", 160)
        self._resolution = self._settings.getSetting("resolution", "720p")
        self._framerate = self._settings.getSetting("framerate", 60)
        self._keyframeInterval = self._settings.getSetting("keyframe_interval", 0)
        self._bframes = self._settings.getSetting("bframes", 0)
        self._micEnabled = self._settings.getSetting("mic_enabled", False)
        self._micGain = self._settings.getSetting("mic_gain", 13.0)
        self._noiseReductionPercent = self._settings.getSetting("noise_reduction_percent", 50)
        self._webcamEnabled = self._settings.getSetting("webcam_enabled", False)
        self._webcamDevice = self._settings.getSetting("webcam_device", "")
        self._webcamPosition = self._settings.getSetting("webcam_position", "bottom-right")
        self._webcamSize = self._settings.getSetting("webcam_size", "medium")
        self._webcamFramerate = self._settings.getSetting("webcam_framerate", 30)
        self._overlayTextEnabled = self._settings.getSetting("overlay_text_enabled", False)
        self._overlayText = self._settings.getSetting("overlay_text", "")
        self._overlayTextPosition = self._settings.getSetting("overlay_text_position", "top-left")
        self._overlayTextSize = self._settings.getSetting("overlay_text_size", "medium")
        self._overlayTimerEnabled = self._settings.getSetting("overlay_timer_enabled", False)
        self._overlayTimerMode = self._settings.getSetting("overlay_timer_mode", "elapsed")
        self._overlayTimerPosition = self._settings.getSetting("overlay_timer_position", "top-right")
        self._overlayLogoEnabled = self._settings.getSetting("overlay_logo_enabled", False)
        self._overlayLogoPosition = self._settings.getSetting("overlay_logo_position", "bottom-left")
        self._recordEnabled = self._settings.getSetting("record_enabled", False)
        self._sceneCardCustomText = self._settings.getSetting("scene_card_custom_text", "")
        self._updateBaseUrl = self._settings.getSetting("update_base_url", "")
        # Scene card active state is transient; never auto-start with a card showing.
        self._sceneCardActive = ""

        await Plugin.saveConfig(self)
        return

    async def saveConfig(self):
        self._settings.setSetting("platform", self._platform)
        self._settings.setSetting("custom_rtmp_url", self._customRtmpUrl)
        self._settings.setSetting("stream_keys", self._streamKeys)
        self._settings.setSetting("video_bitrate", self._videoBitrate)
        self._settings.setSetting("audio_bitrate", self._audioBitrate)
        self._settings.setSetting("resolution", self._resolution)
        self._settings.setSetting("framerate", self._framerate)
        self._settings.setSetting("keyframe_interval", self._keyframeInterval)
        self._settings.setSetting("bframes", self._bframes)
        self._settings.setSetting("mic_enabled", self._micEnabled)
        self._settings.setSetting("mic_gain", self._micGain)
        self._settings.setSetting("noise_reduction_percent", self._noiseReductionPercent)
        self._settings.setSetting("webcam_enabled", self._webcamEnabled)
        self._settings.setSetting("webcam_device", self._webcamDevice)
        self._settings.setSetting("webcam_position", self._webcamPosition)
        self._settings.setSetting("webcam_size", self._webcamSize)
        self._settings.setSetting("webcam_framerate", self._webcamFramerate)
        self._settings.setSetting("overlay_text_enabled", self._overlayTextEnabled)
        self._settings.setSetting("overlay_text", self._overlayText)
        self._settings.setSetting("overlay_text_position", self._overlayTextPosition)
        self._settings.setSetting("overlay_text_size", self._overlayTextSize)
        self._settings.setSetting("overlay_timer_enabled", self._overlayTimerEnabled)
        self._settings.setSetting("overlay_timer_mode", self._overlayTimerMode)
        self._settings.setSetting("overlay_timer_position", self._overlayTimerPosition)
        self._settings.setSetting("overlay_logo_enabled", self._overlayLogoEnabled)
        self._settings.setSetting("overlay_logo_position", self._overlayLogoPosition)
        self._settings.setSetting("record_enabled", self._recordEnabled)
        self._settings.setSetting("scene_card_custom_text", self._sceneCardCustomText)
        self._settings.setSetting("update_base_url", self._updateBaseUrl)
        return

    async def _main(self):
        loop = asyncio.get_event_loop()
        self._watchdog_task = loop.create_task(Plugin.watchdog(self))
        await Plugin.loadConfig(self)
        await Plugin.ensure_stream_keys_template(self)
        return

    async def _unload(self):
        logger.info("Unload was called")
        if await Plugin.is_streaming(self):
            logger.info("Cleaning up")
            await Plugin.stop_streaming(self)
        await Plugin.saveConfig(self)
        return
