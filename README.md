# Kindle Voyage Desk Dashboard

A lightweight Windows-hosted E-Ink dashboard tailored for the **Kindle Voyage (`NM460GZ`, 1072 × 1448, 300 PPI)**.

Shows:
- **Date & Time** (24h default, `--12h` optional)
- **Windows PC Telemetry**: CPU %, frequency, core/thread count, NVIDIA GPU load/temp/VRAM (`nvidia-smi`), RAM usage, Disk `C:` usage, live network throughput, and uptime
- **Spotify Now Playing**: Track title, artist, album, playback status (`PLAYING`/`PAUSED`/`IDLE`), progress bar, and 16-level Floyd-Steinberg dithered album art — pulled directly from **Windows Media Control (SMTC)** with **zero API keys or Spotify Developer setup**.

---

## 1. Run on Your Windows PC

Double-click **`start.bat`** or run in PowerShell:

```powershell
.\.venv\Scripts\python.exe server.py --port 8080 --refresh 15
```

- **PC Preview:** `http://localhost:8080/`
- **Raw Kindle PNG:** `http://<YOUR_PC_IP>:8080/dashboard.png`
- **Kindle Browser Mode (no jailbreak):** `http://<YOUR_PC_IP>:8080/kindle`

### Windows Firewall (one-time)
Allow port `8080` on your Private network so the Kindle can reach your PC:
```powershell
New-NetFirewallRule -DisplayName "Kindle Dashboard" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow -Profile Private
```

---

## 2. Display on Your Kindle Voyage

### Option A: Quick Test (No Jailbreak Needed)
1. On the Kindle home screen, type `~ds` in the search bar and press Enter (disables sleep/screensaver until next reboot).
2. Open the Kindle **Experimental Browser** and navigate to:
   `http://<YOUR_PC_IP>:8080/kindle`

### Option B: Full-Screen Native E-Ink (Jailbroken — Recommended)
1. Jailbreak firmware `5.13.3` via [kindlemodding.org](https://kindlemodding.org) (**KindleBreak** or **WinterBreak**), then install **KUAL**, **MRPI**, and **USBNetwork** (or **FBInk**).
2. Edit `SERVER_URL` at the top of `kindle/dashboard.sh` with your PC's IP address (or `192.168.15.201` if connecting over USBNetwork).
3. Copy `kindle/dashboard.sh` to `/mnt/us/dashboard/dashboard.sh` on your Kindle.
4. SSH into your Kindle and run:
   ```sh
   sh /mnt/us/dashboard/dashboard.sh
   ```
   Press `Ctrl+C` (or reboot the Kindle) anytime to restore the normal Kindle interface.
