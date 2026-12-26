"""Collectors for Date/Time, Windows PC telemetry, and Spotify (via Windows SMTC)."""

from __future__ import annotations

import asyncio
import datetime as dt
import email
from email.header import decode_header
import hashlib
import imaplib
import io
import json
import math
import platform
import re
import socket
import subprocess
import time
import urllib.request
import winreg
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import psutil


@dataclass
class GpuStats:
    available: bool = False
    name: str = "N/A"
    util_pct: float = 0.0
    temp_c: float = 0.0
    power_w: Optional[float] = None
    mem_used_gb: float = 0.0
    mem_total_gb: float = 0.0


@dataclass
class PcStats:
    hostname: str = ""
    cpu_name: str = "Ryzen 5 7500X3D"
    cpu_pct: float = 0.0
    cpu_temp_c: Optional[float] = None
    cpu_watts: Optional[float] = None
    cpu_freq_ghz: float = 0.0
    cpu_cores: int = 0
    cpu_threads: int = 0
    ram_pct: float = 0.0
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    disk_free_gb: float = 0.0
    ping_ms: Optional[int] = None
    net_down_mbps: float = 0.0
    net_up_mbps: float = 0.0
    net_rx_gb: float = 0.0
    net_tx_gb: float = 0.0
    uptime_str: str = ""
    gpu: GpuStats = field(default_factory=GpuStats)


@dataclass
class MediaState:
    active: bool = False
    is_spotify: bool = False
    source_name: str = "Spotify"
    status: str = "IDLE"  # PLAYING, PAUSED, IDLE
    title: str = ""
    artist: str = ""
    album: str = ""
    position_sec: float = 0.0
    duration_sec: float = 0.0
    thumbnail_bytes: Optional[bytes] = None


@dataclass
class WeatherState:
    available: bool = False
    city: str = ""
    temp_c: float = 0.0
    feels_like_c: float = 0.0
    humidity_pct: int = 0
    condition: str = ""


@dataclass
class EmailItem:
    sender: str = ""
    subject: str = ""


@dataclass
class GmailState:
    configured: bool = False
    unread_count: int = 0
    messages: list[EmailItem] = field(default_factory=list)
    error: str = ""


@dataclass
class AudioState:
    vol_muted: bool = False
    mic_muted: bool = False
    vol_pct: int = 0


@dataclass
class GamingState:
    active: bool = False
    cpu_max_temp_c: Optional[float] = None
    cpu_max_watts: Optional[float] = None
    gpu_max_temp_c: Optional[float] = None
    gpu_max_watts: Optional[float] = None


@dataclass
class DashboardState:
    now: dt.datetime
    pc: PcStats
    media: MediaState
    weather: WeatherState
    gmail: GmailState
    audio: AudioState
    gaming: GamingState
    pc_locked: bool
    local_ip: str


class NetRateTracker:
    """Computes live network throughput between dashboard renders."""

    def __init__(self) -> None:
        counters = psutil.net_io_counters()
        self._last_recv = counters.bytes_recv
        self._last_sent = counters.bytes_sent
        self._last_time = time.monotonic()

    def sample_mbps(self) -> tuple[float, float]:
        now = time.monotonic()
        elapsed = max(now - self._last_time, 0.1)
        counters = psutil.net_io_counters()
        down_mbps = ((counters.bytes_recv - self._last_recv) * 8.0) / (elapsed * 1_000_000.0)
        up_mbps = ((counters.bytes_sent - self._last_sent) * 8.0) / (elapsed * 1_000_000.0)
        self._last_recv = counters.bytes_recv
        self._last_sent = counters.bytes_sent
        self._last_time = now
        return max(0.0, down_mbps), max(0.0, up_mbps)


_net_tracker = NetRateTracker()
# Prime psutil CPU counter once on import
psutil.cpu_percent(interval=None)


def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _format_uptime(boot_ts: float) -> str:
    delta = int(time.time() - boot_ts)
    days, rem = divmod(delta, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def collect_gpu_stats() -> GpuStats:
    """Query NVIDIA GPU stats via nvidia-smi if available."""
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
        if not out:
            return GpuStats()
        first_line = out.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) < 5:
            return GpuStats()
        name = parts[0].replace("NVIDIA GeForce ", "")
        power_w: Optional[float] = None
        if len(parts) >= 6:
            try:
                power_w = float(parts[5])
            except ValueError:
                power_w = None
        return GpuStats(
            available=True,
            name=name,
            util_pct=float(parts[1]),
            temp_c=float(parts[2]),
            power_w=power_w,
            mem_used_gb=float(parts[3]) / 1024.0,
            mem_total_gb=float(parts[4]) / 1024.0,
        )
    except Exception:
        return GpuStats()


def get_cpu_name() -> str:
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            raw, _ = winreg.QueryValueEx(key, "ProcessorNameString")
        name = str(raw).strip()
        for prefix in ("AMD ", "Intel(R) Core(TM) "):
            if name.startswith(prefix):
                name = name[len(prefix):]
        # Strip trailing core count suffix like "6-Core Processor"
        if "-Core Processor" in name:
            name = name.rsplit(" ", 2)[0]
        return name.strip() or "Ryzen 5 7500X3D"
    except Exception:
        return "Ryzen 5 7500X3D"


_CPU_NAME = get_cpu_name()
_LAST_CPU_TEMP: Optional[float] = None
_LAST_CPU_WATTS: Optional[float] = None
_LAST_CPU_TEMP_TS: float = 0.0
_LAST_PING_MS: Optional[int] = None
_LAST_PING_TS: float = 0.0
_LAST_GMAIL: GmailState = GmailState()
_LAST_GMAIL_TS: float = 0.0
_LAST_WEATHER: WeatherState = WeatherState()
_LAST_WEATHER_TS: float = 0.0
_GEO_CACHE: Optional[tuple[float, float, str]] = None
_GMAIL_CONFIG_PATH = Path(__file__).resolve().parent / "gmail_config.json"
_WEATHER_CONFIG_PATH = Path(__file__).resolve().parent / "weather_config.json"


class GamingTracker:
    """Detects active gaming sessions (GPU load/power) and tracks session peak temps/watts."""

    COOLDOWN_SEC = 180.0

    def __init__(self) -> None:
        self._last_high_load_ts: float = 0.0
        self._active: bool = False
        self._cpu_max_temp: Optional[float] = None
        self._cpu_max_watts: Optional[float] = None
        self._gpu_max_temp: Optional[float] = None
        self._gpu_max_watts: Optional[float] = None

    def update(self, pc: PcStats) -> GamingState:
        now = time.monotonic()
        gpu_busy = pc.gpu.available and (
            pc.gpu.util_pct >= 35.0 or (pc.gpu.power_w is not None and pc.gpu.power_w >= 65.0)
        )

        if gpu_busy:
            if not self._active:
                # Starting a fresh gaming session — reset previous session peaks
                self._cpu_max_temp = None
                self._cpu_max_watts = None
                self._gpu_max_temp = None
                self._gpu_max_watts = None
            self._active = True
            self._last_high_load_ts = now
        elif self._active and (now - self._last_high_load_ts) > self.COOLDOWN_SEC:
            self._active = False

        if self._active:
            if pc.cpu_temp_c is not None:
                self._cpu_max_temp = max(self._cpu_max_temp or pc.cpu_temp_c, pc.cpu_temp_c)
            if pc.cpu_watts is not None:
                self._cpu_max_watts = max(self._cpu_max_watts or pc.cpu_watts, pc.cpu_watts)
            if pc.gpu.available:
                self._gpu_max_temp = max(self._gpu_max_temp or pc.gpu.temp_c, pc.gpu.temp_c)
                if pc.gpu.power_w is not None:
                    self._gpu_max_watts = max(self._gpu_max_watts or pc.gpu.power_w, pc.gpu.power_w)

        return GamingState(
            active=self._active,
            cpu_max_temp_c=self._cpu_max_temp,
            cpu_max_watts=self._cpu_max_watts,
            gpu_max_temp_c=self._gpu_max_temp,
            gpu_max_watts=self._gpu_max_watts,
        )


_gaming_tracker = GamingTracker()


def collect_audio_state() -> AudioState:
    """Read default Windows speaker and microphone mute states via pycaw."""
    try:
        import comtypes
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        comtypes.CoInitialize()
        vol_muted = False
        vol_pct = 0
        mic_muted = False

        try:
            spk = AudioUtilities.GetSpeakers()
            if spk is not None:
                ep = getattr(spk, "EndpointVolume", None)
                if ep is None:
                    iface = spk.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
                    ep = iface.QueryInterface(IAudioEndpointVolume)
                vol_muted = bool(ep.GetMute())
                vol_pct = int(round(ep.GetMasterVolumeLevelScalar() * 100))
        except Exception:
            pass

        try:
            mic = AudioUtilities.GetMicrophone()
            if mic is not None:
                ep = getattr(mic, "EndpointVolume", None)
                if ep is None:
                    iface = mic.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
                    ep = iface.QueryInterface(IAudioEndpointVolume)
                mic_muted = bool(ep.GetMute())
        except Exception:
            pass

        return AudioState(vol_muted=vol_muted, mic_muted=mic_muted, vol_pct=vol_pct)
    except Exception:
        return AudioState()

WMO_CODES = {
    0: "Clear",
    1: "Mostly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime Fog",
    51: "Light Drizzle",
    53: "Drizzle",
    55: "Heavy Drizzle",
    61: "Light Rain",
    63: "Rain",
    65: "Heavy Rain",
    71: "Light Snow",
    73: "Snow",
    75: "Heavy Snow",
    80: "Rain Showers",
    81: "Showers",
    82: "Heavy Showers",
    95: "Thunderstorm",
    96: "T-Storm & Hail",
    99: "Severe T-Storm",
}


def is_pc_locked() -> bool:
    """Return True if the Windows lock screen (LogonUI) is currently active."""
    try:
        for proc in psutil.process_iter(["name"]):
            if (proc.info.get("name") or "").lower() == "logonui.exe":
                return True
    except Exception:
        pass
    return False


def _get_location() -> tuple[float, float, str]:
    global _GEO_CACHE
    if _GEO_CACHE is not None:
        return _GEO_CACHE
    if _WEATHER_CONFIG_PATH.exists():
        try:
            cfg = json.loads(_WEATHER_CONFIG_PATH.read_text(encoding="utf-8"))
            _GEO_CACHE = (float(cfg["lat"]), float(cfg["lon"]), str(cfg.get("city", "")))
            return _GEO_CACHE
        except Exception:
            pass
    try:
        with urllib.request.urlopen("http://ip-api.com/json/?fields=status,city,lat,lon", timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            if data.get("status") == "success":
                _GEO_CACHE = (float(data["lat"]), float(data["lon"]), str(data.get("city", "")))
                return _GEO_CACHE
    except Exception:
        pass
    _GEO_CACHE = (1.3343, 103.8563, "Toa Payoh")
    return _GEO_CACHE


def collect_weather() -> WeatherState:
    """Fetch local weather via Open-Meteo (cached for 20 minutes, zero API key)."""
    global _LAST_WEATHER, _LAST_WEATHER_TS
    now = time.monotonic()
    if _LAST_WEATHER.available and (now - _LAST_WEATHER_TS) < 1200.0:
        return _LAST_WEATHER
    if not _LAST_WEATHER.available and _LAST_WEATHER_TS > 0 and (now - _LAST_WEATHER_TS) < 120.0:
        return _LAST_WEATHER

    _LAST_WEATHER_TS = now
    try:
        lat, lon, city = _get_location()
        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat:.4f}&longitude={lon:.4f}"
            f"&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code"
        )
        with urllib.request.urlopen(url, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        cur = data.get("current", {})
        code = int(cur.get("weather_code", 0))
        _LAST_WEATHER = WeatherState(
            available=True,
            city=city,
            temp_c=float(cur.get("temperature_2m", 0.0)),
            feels_like_c=float(cur.get("apparent_temperature", 0.0)),
            humidity_pct=int(cur.get("relative_humidity_2m", 0)),
            condition=WMO_CODES.get(code, "Cloudy"),
        )
    except Exception:
        pass
    return _LAST_WEATHER


def _find_lhm_cpu_sensors(node: dict, found: dict) -> None:
    """Recursively extract CPU temp and CPU package power from LibreHardwareMonitor JSON."""
    text = str(node.get("Text", ""))
    val = str(node.get("Value", ""))
    sensor_id = str(node.get("SensorId", "")).lower()
    stype = str(node.get("Type", "")).lower()

    if found.get("temp") is None:
        preferred = ("Core (Tctl/Tdie)", "CPU Package", "Tdie", "Tctl", "CCD1 (Tdie)", "Package")
        if any(k.lower() in text.lower() for k in preferred) and ("°C" in val or "C" in val):
            try:
                found["temp"] = float(val.split()[0].replace(",", "."))
            except ValueError:
                pass

    if found.get("watts") is None:
        is_cpu_power = (stype == "power" or val.endswith(" W")) and (
            "cpu" in sensor_id or "package" in text.lower()
        )
        if is_cpu_power and ("package" in text.lower() or sensor_id.endswith("/power/0")):
            try:
                found["watts"] = float(val.split()[0].replace(",", "."))
            except ValueError:
                pass

    for child in node.get("Children", []):
        _find_lhm_cpu_sensors(child, found)


def collect_cpu_sensors() -> tuple[Optional[float], Optional[float]]:
    """Read CPU temp (°C) and package power (W) from LibreHardwareMonitor (HTTP/WMI)."""
    global _LAST_CPU_TEMP, _LAST_CPU_WATTS, _LAST_CPU_TEMP_TS
    now = time.monotonic()
    if (now - _LAST_CPU_TEMP_TS) < 5.0:
        return _LAST_CPU_TEMP, _LAST_CPU_WATTS

    temp: Optional[float] = None
    watts: Optional[float] = None

    # 1. LibreHardwareMonitor built-in HTTP server (fast)
    for host in ("127.0.0.1", "localhost"):
        try:
            with urllib.request.urlopen(f"http://{host}:8085/data.json", timeout=1.2) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                found: dict = {}
                _find_lhm_cpu_sensors(data, found)
                temp = found.get("temp")
                watts = found.get("watts")
                if temp is not None or watts is not None:
                    break
        except Exception:
            pass

    # 2. LibreHardwareMonitor / OpenHardwareMonitor WMI fallback
    if temp is None:
        ps_cmd = (
            "$t = $null; $w = $null; "
            "foreach ($ns in @('root/LibreHardwareMonitor','root/OpenHardwareMonitor')) { "
            "  $sensors = Get-CimInstance -Namespace $ns -ClassName Sensor -ErrorAction SilentlyContinue; "
            "  if ($sensors) { "
            "    $ts = $sensors | Where-Object { $_.SensorType -eq 'Temperature' -and $_.Name -match 'Tctl|Tdie|CPU Package|Core \\(Tctl' } | Select-Object -First 1 -ExpandProperty Value; "
            "    $ws = $sensors | Where-Object { $_.SensorType -eq 'Power' -and $_.Name -match 'Package' } | Select-Object -First 1 -ExpandProperty Value; "
            "    if ($ts) { $t = [double]$ts }; if ($ws) { $w = [double]$ws }; break "
            "  } "
            "}; "
            "if ($null -ne $t -or $null -ne $w) { \"$t,$w\" }"
        )
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2.5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).strip()
            if out and "," in out:
                t_s, w_s = out.splitlines()[-1].split(",", 1)
                if t_s.strip():
                    parsed = float(t_s.strip())
                    if 5.0 < parsed < 125.0:
                        temp = parsed
                if w_s.strip():
                    watts = float(w_s.strip())
        except Exception:
            pass

    _LAST_CPU_TEMP = temp
    _LAST_CPU_WATTS = watts
    _LAST_CPU_TEMP_TS = now
    return temp, watts


def collect_ping_ms(host: str = "1.1.1.1") -> Optional[int]:
    """Measure internet latency in ms (cached for 20 seconds)."""
    global _LAST_PING_MS, _LAST_PING_TS
    now = time.monotonic()
    if (now - _LAST_PING_TS) < 20.0:
        return _LAST_PING_MS
    _LAST_PING_TS = now
    try:
        out = subprocess.check_output(
            ["ping", "-n", "1", "-w", "1500", host],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        m = re.search(r"time[=<]\s*(\d+)\s*ms", out, re.IGNORECASE)
        if m:
            _LAST_PING_MS = int(m.group(1))
            return _LAST_PING_MS
    except Exception:
        pass
    return _LAST_PING_MS


def _decode_mime(raw: str) -> str:
    if not raw:
        return ""
    parts = decode_header(raw)
    out = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            out.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(str(chunk))
    return " ".join("".join(out).split())


def collect_gmail() -> GmailState:
    """Read unread Gmail count & latest subjects via IMAP (cached 60s, uses gmail_config.json)."""
    global _LAST_GMAIL, _LAST_GMAIL_TS
    if not _GMAIL_CONFIG_PATH.exists():
        return GmailState(configured=False)

    now = time.monotonic()
    if _LAST_GMAIL.configured and (now - _LAST_GMAIL_TS) < 60.0:
        return _LAST_GMAIL
    _LAST_GMAIL_TS = now

    try:
        cfg = json.loads(_GMAIL_CONFIG_PATH.read_text(encoding="utf-8"))
        user = str(cfg.get("email", "")).strip()
        app_pw = str(cfg.get("app_password", "")).replace(" ", "").strip()
        if not user or not app_pw or "your-email" in user:
            return GmailState(configured=False)

        imap = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=6)
        try:
            imap.login(user, app_pw)
            imap.select("INBOX", readonly=True)
            status, data = imap.search(None, "UNSEEN")
            if status != "OK":
                return GmailState(configured=True, error="Search failed")
            ids = data[0].split() if data and data[0] else []
            unread_count = len(ids)
            messages: list[EmailItem] = []
            # Fetch latest 3 unread messages (newest first)
            for msg_id in reversed(ids[-3:]):
                st, msg_data = imap.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
                if st == "OK" and msg_data and isinstance(msg_data[0], tuple):
                    msg = email.message_from_bytes(msg_data[0][1])
                    raw_from = _decode_mime(msg.get("From", ""))
                    # Extract display name or email
                    sender = raw_from.split("<")[0].strip().strip('"') or raw_from
                    subj = _decode_mime(msg.get("Subject", "")) or "(No Subject)"
                    messages.append(EmailItem(sender=sender, subject=subj))
            _LAST_GMAIL = GmailState(configured=True, unread_count=unread_count, messages=messages)
        finally:
            try:
                imap.logout()
            except Exception:
                pass
    except Exception as exc:
        _LAST_GMAIL = GmailState(configured=True, error=str(exc)[:60])
    return _LAST_GMAIL


def collect_pc_stats() -> PcStats:
    cpu_pct = psutil.cpu_percent(interval=0.2)
    freq = psutil.cpu_freq()
    cpu_freq_ghz = (freq.current / 1000.0) if freq else 0.0
    cpu_temp, cpu_watts = collect_cpu_sensors()

    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\")
    down_mbps, up_mbps = _net_tracker.sample_mbps()
    net_io = psutil.net_io_counters()

    return PcStats(
        hostname=platform.node(),
        cpu_name=_CPU_NAME,
        cpu_pct=cpu_pct,
        cpu_temp_c=cpu_temp,
        cpu_watts=cpu_watts,
        cpu_freq_ghz=cpu_freq_ghz,
        cpu_cores=psutil.cpu_count(logical=False) or 0,
        cpu_threads=psutil.cpu_count(logical=True) or 0,
        ram_pct=vm.percent,
        ram_used_gb=vm.used / (1024**3),
        ram_total_gb=vm.total / (1024**3),
        disk_free_gb=disk.free / (1024**3),
        ping_ms=collect_ping_ms(),
        net_down_mbps=down_mbps,
        net_up_mbps=up_mbps,
        net_rx_gb=net_io.bytes_recv / (1024**3),
        net_tx_gb=net_io.bytes_sent / (1024**3),
        uptime_str=_format_uptime(psutil.boot_time()),
        gpu=collect_gpu_stats(),
    )


async def _collect_media_async() -> MediaState:
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as MediaManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
        )
        from winrt.windows.storage.streams import Buffer, InputStreamOptions
    except ImportError:
        return MediaState()

    try:
        manager = await MediaManager.request_async()
        sessions = list(manager.get_sessions())
        if not sessions:
            return MediaState()

        # Prefer Spotify session if open; otherwise fall back to current active session
        target = None
        is_spotify = False
        for s in sessions:
            app_id = (s.source_app_user_model_id or "").lower()
            if "spotify" in app_id:
                target = s
                is_spotify = True
                break

        if target is None:
            target = manager.get_current_session() or sessions[0]
            app_id = (target.source_app_user_model_id or "").lower()
            is_spotify = "spotify" in app_id

        playback_info = target.get_playback_info()
        pb_status = playback_info.playback_status
        if pb_status == PlaybackStatus.PLAYING:
            status_str = "PLAYING"
        elif pb_status == PlaybackStatus.PAUSED:
            status_str = "PAUSED"
        else:
            status_str = "IDLE"

        props = await target.try_get_media_properties_async()
        title = (props.title or "").strip()
        artist = (props.artist or "").strip()
        album = (props.album_title or "").strip()

        if not title and not artist:
            return MediaState(is_spotify=is_spotify)

        timeline = target.get_timeline_properties()
        pos_sec = max(0.0, timeline.position.total_seconds()) if timeline else 0.0
        dur_sec = max(0.0, timeline.end_time.total_seconds()) if timeline else 0.0
        if timeline and status_str == "PLAYING" and dur_sec > 0:
            last_upd = timeline.last_updated_time
            if last_upd is not None and last_upd.year > 2000:
                rate = playback_info.playback_rate if playback_info.playback_rate is not None else 1.0
                elapsed = (dt.datetime.now(dt.timezone.utc) - last_upd).total_seconds()
                if elapsed > 0:
                    pos_sec = min(dur_sec, pos_sec + elapsed * rate)

        thumb_bytes: Optional[bytes] = None
        if props.thumbnail is not None:
            try:
                stream = await props.thumbnail.open_read_async()
                size = int(stream.size)
                if size > 0:
                    buf = Buffer(size)
                    read_buf = await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
                    thumb_bytes = bytes(read_buf)
            except Exception:
                thumb_bytes = None

        source_label = "SPOTIFY" if is_spotify else (
            (target.source_app_user_model_id or "MEDIA").split("!")[0].replace(".exe", "").upper()[:18]
        )

        return MediaState(
            active=True,
            is_spotify=is_spotify,
            source_name=source_label,
            status=status_str,
            title=title,
            artist=artist,
            album=album,
            position_sec=pos_sec,
            duration_sec=dur_sec,
            thumbnail_bytes=thumb_bytes,
        )
    except Exception:
        return MediaState()


def collect_media_state() -> MediaState:
    try:
        return asyncio.run(_collect_media_async())
    except Exception:
        return MediaState()


def compute_state_version(state: DashboardState) -> str:
    """Compact hash that changes whenever meaningful visible dashboard state changes."""
    # Bucket media progress to 15s intervals while playing so bar moves smoothly without constant redraws
    prog_bucket = int(state.media.position_sec // 15) if (state.media.active and state.media.status == "PLAYING") else int(state.media.position_sec // 60)
    top_mail = state.gmail.messages[0].subject[:32] if state.gmail.messages else ""
    parts = [
        state.now.strftime("%Y%m%d%H%M"),
        "1" if state.pc_locked else "0",
        f"{int(state.pc.cpu_pct // 10)}",
        f"{int((state.pc.cpu_temp_c or 0) // 3)}",
        f"{int(state.pc.gpu.util_pct // 10)}",
        f"{int(state.pc.gpu.temp_c // 3)}",
        f"{int(state.pc.ram_pct // 5)}",
        "1" if state.gaming.active else "0",
        "1" if state.audio.vol_muted else "0",
        "1" if state.audio.mic_muted else "0",
        state.media.status if state.media.active else "IDLE",
        state.media.title[:40],
        state.media.artist[:30],
        str(prog_bucket),
        str(state.gmail.unread_count),
        top_mail,
        f"{int(state.weather.temp_c)}-{state.weather.condition}" if state.weather.available else "",
    ]
    return hashlib.md5("|".join(parts).encode("utf-8", errors="ignore")).hexdigest()[:12]


def collect_all() -> DashboardState:
    pc = collect_pc_stats()
    return DashboardState(
        now=dt.datetime.now(),
        pc=pc,
        media=collect_media_state(),
        weather=collect_weather(),
        gmail=collect_gmail(),
        audio=collect_audio_state(),
        gaming=_gaming_tracker.update(pc),
        pc_locked=is_pc_locked(),
        local_ip=get_local_ip(),
    )
