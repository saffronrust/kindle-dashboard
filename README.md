# Kindle Voyage E-Ink Desk Dashboard

A lightweight, Windows-hosted E-Ink desk dashboard designed for a repurposed **Kindle Voyage (`NM460GZ`, 1448 × 1072 landscape, 300 PPI)** sitting beside your monitor.

| Dark Theme (Spotify Playing) | Light Theme (Gmail Idle Swap) |
| :---: | :---: |
| ![Dark Theme Preview](docs/preview_dark.png) | ![Light Theme Preview](docs/preview_light.png) |

---

## Features

- **1448 × 1072 Landscape E-Ink Layout (Light & Dark Themes)**
  - Pure black-and-white / 16-level grayscale rendering tuned for crisp 300 PPI E-Ink, with both **Light** and **Dark (inverted)** themes selectable directly from the Kindle’s KUAL menu.
- **12-Hour Clock, Date & Localized Weather**
  - Giant glanceable 12-hour clock (`--24h` optional), date, and live weather pill (temperature, condition, humidity) via Open-Meteo (zero API key required), pinned to your exact neighborhood/coordinates.
- **Live Media Display (Spotify, YouTube, Chrome & Windows Media)**
  - Pulls track title, artist, album, playback status (`PLAYING`/`PAUSED`), live progress bar (with elapsed-time & playback-rate interpolation), and 16-level Floyd-Steinberg dithered cover art directly from **Windows Media Control (SMTC)**—no Spotify API keys or OAuth needed.
  - Full **Japanese, Chinese, and Korean (CJK)** typography & character-level wrapping via Windows’ built-in Yu Gothic / Malgun Gothic fonts.
- **Gmail Unread Notifications & Smart Idle Swap**
  - Prominent **`✉ N NEW EMAILS`** pill in the top bar whenever you have unread mail.
  - When no media is playing, the media panel automatically swaps to a **Gmail Inbox** view showing your latest 3 unread emails (sender & subject).
- **PC Telemetry & Gaming Session Peak-Temp Tracker**
  - Real-time **CPU** (% load, temp, package wattage, clock speed), **GPU** (% load, temp, wattage, VRAM via `nvidia-smi`), **Memory** (used/total GB), and **Network** (live `↓/↑ Mbps`, ping latency in `ms`, and session total RX/TX).
  - Automatically detects **Gaming Mode** (when GPU load ≥ 35% or power ≥ 65W), shows an inverted **`GAMING`** badge, and tracks session peak CPU/GPU temperatures (`MAX °C`).
- **Audio & Microphone Mute Badges**
  - Live **`MIC MUTED`** and **`VOL MUTED`** alert pills in the top bar via Windows Core Audio (`pycaw`).
- **Kindle Battery Indicator**
  - Displays the Kindle’s own battery icon, percentage, `CHG` (charging), and `LOW` (≤ 20%) in the top-right bar so you know when to top it up.
- **Smart Change Detection & Auto-Sleep**
  - Polls a lightweight 20-byte `/api/version` endpoint every **3 seconds** and only redraws the E-Ink screen when something meaningfully changes (song change, new email, mute toggle, minute tick, or load/temp shift).
  - Automatically lets the Kindle sleep when you lock (`Win+L`) or shut down your Windows PC, and wakes back up when your PC returns.

---

## Setup Guide

### 1. Windows PC Setup

**Prerequisites:** Windows 10/11, Python 3.11+

```powershell
git clone https://github.com/saffronrust/kindle-dashboard.git
cd kindle-dashboard
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

**Allow port `8080` through Windows Firewall** (run once in an elevated PowerShell):
```powershell
New-NetFirewallRule -DisplayName "Kindle Dashboard" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow -Profile Private
```

**Test locally:** Double-click `start.bat` and open `http://localhost:8080/` in your browser.

---

### 2. CPU Temperature & Wattage (LibreHardwareMonitor)

Windows does not natively expose AMD Ryzen (`Tctl/Tdie`) or Intel CPU package temps/wattage without a sensor provider.

1. Install **LibreHardwareMonitor**:
   ```powershell
   winget install LibreHardwareMonitor.LibreHardwareMonitor
   ```
2. Launch it (as Administrator) and enable these settings under **Options**:
   - **Minimize to Tray**
   - **Minimize on Close**
   - **Start Minimized**
   - **Run On Windows Startup**
   - **Remote Web Server → Run** (port `8085`, recommended for ~5ms reads; WMI is also supported automatically as a fallback)

*(NVIDIA GPU temperature, VRAM, and wattage work automatically via `nvidia-smi`.)*

---

### 3. Gmail Notifications (`gmail_config.json`)

Uses Python’s built-in read-only IMAP over SSL (`imap.gmail.com:993`, checked every 60 seconds). Credentials stay strictly local on your PC and are ignored by Git.

1. Make sure **2-Step Verification** is enabled on your Google Account.
2. Create an App Password at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) (e.g., named `Kindle Dashboard`).
3. Copy `gmail_config.example.json` to **`gmail_config.json`** and fill in your credentials:
   ```json
   {
     "email": "your-email@gmail.com",
     "app_password": "xxxx xxxx xxxx xxxx"
   }
   ```

---

### 4. Localized Weather (`weather_config.json`)

By default, the dashboard auto-detects your approximate location by IP. To pin weather to your exact neighborhood (and prevent VPNs from changing it):

1. Copy `weather_config.example.json` to **`weather_config.json`**.
2. Set your town/city name and latitude/longitude (right-click anywhere in Google Maps to copy coordinates):
   ```json
   {
     "city": "Singapore",
     "lat": 1.3521,
     "lon": 103.8198
   }
   ```

---

### 5. Silent Windows Auto-Start

To run the dashboard server invisibly in the background whenever Windows boots (no console window):

1. Edit the path inside `start_silent.vbs` if you cloned the repo into a different folder.
2. Create a shortcut to `wscript.exe "<path>\start_silent.vbs"` inside your Windows Startup folder (`Win+R` → `shell:startup`).
3. Use `restart_server.bat` anytime you want to restart the silent background server, or `remove_autostart.bat` to remove the Startup shortcut.

---

### 6. Kindle Voyage Setup

#### Option A: Fullscreen Native E-Ink (Jailbroken — Recommended)
1. Jailbreak your Kindle Voyage following [kindlemodding.org](https://kindlemodding.org) (e.g., **WinterBreak** on firmware `5.13.6`), then install the **Hotfix**, **MRPI**, and **KUAL**.
2. Edit `PC_IP` in `kindle/extensions/desk-dashboard/run.sh` to match your Windows PC’s local IP address.
3. Plug your Kindle into your PC via USB and copy `kindle/extensions/desk-dashboard` into the Kindle’s `extensions\` folder (so it becomes `extensions\desk-dashboard\`).
4. Safely eject the Kindle, then open **KUAL → Desk Dashboard → Start Fullscreen (Light / Dark)**.
   - To exit back to the normal Kindle screen, open KUAL → **Stop Dashboard** (or hold the power button to restart).

#### Option B: Quick Preview (No Jailbreak)
1. Type `~ds` in the Kindle home search bar to disable screensaver/sleep.
2. Open the Kindle Experimental Browser to `http://<YOUR_PC_IP>:8080/kindle` (append `?rotate=90` to flip orientation).

---

## Repository Structure

```text
kindle-dashboard/
├── collectors.py                   # Collects PC telemetry, LibreHardwareMonitor, nvidia-smi, weather, SMTC media, audio mute & Gmail IMAP
├── renderer.py                     # 1448×1072 (300 PPI) E-Ink Pillow renderer (Light & Dark themes, CJK fonts, dithered album art)
├── server.py                       # Lightweight HTTP server (/dashboard.png, /api/version, /api/state, /preview, /kindle)
├── requirements.txt                # Python dependencies
├── start.bat                       # Launch dashboard server with visible console window
├── start_silent.vbs                # Silent background launcher (pythonw.exe, no console window)
├── restart_server.bat              # One-click restart for the silent background server
├── remove_autostart.bat            # Removes the Windows Startup shortcut
├── gmail_config.example.json       # Template for local Gmail IMAP credentials (copy to gmail_config.json)
├── weather_config.example.json     # Template for pinned weather coordinates (copy to weather_config.json)
├── docs/                           # Showcase screenshots for the README
│   ├── preview_dark.png
│   └── preview_light.png
└── kindle/
    ├── dashboard.sh                # Standalone SSH client script for jailbroken Kindles
    └── extensions/
        └── desk-dashboard/         # Drop-in KUAL extension for one-tap Light/Dark fullscreen launch
            ├── config.xml          # KUAL extension metadata
            ├── menu.json           # KUAL menu entries (Start Light, Start Dark, Stop)
            └── run.sh              # Smart 3s /api/version poller, battery reporter & auto-sleep handler
```

---

## Endpoints

| Endpoint | Description |
| --- | --- |
| `GET /` or `/preview` | Live PC browser preview inside a Kindle bezel |
| `GET /dashboard.png` | Rendered `1448×1072` grayscale PNG (`?rotate=270&theme=dark&bat=82&chg=0`) |
| `GET /api/version` | Lightweight change-detection hash + `X-Kindle-Sleep` header |
| `GET /api/state` | Current telemetry, weather, media, audio, and Gmail state as JSON |
| `GET /kindle` | Preloaded auto-swapping browser view for non-jailbroken Kindles |
