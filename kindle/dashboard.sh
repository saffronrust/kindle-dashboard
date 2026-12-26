#!/bin/sh
# Kindle Voyage (NM460GZ, 1072x1448) Desk Dashboard Client
# Place on your jailbroken Kindle at: /mnt/us/dashboard/dashboard.sh
# Run via SSH or KUAL.

# ── Configuration ─────────────────────────────────────────────────────────────
SERVER_URL="http://192.168.68.59:8080/dashboard.png?rotate=270"  # Landscape rotated 270° for portrait E-Ink framebuffer (use rotate=90 to flip)
REFRESH_SEC=30                                         # Refresh interval in seconds (15-60s recommended for live PC/Spotify)
FULL_REFRESH_EVERY=10                                  # Full flashing refresh every N updates to clear E-Ink ghosting
TMP_IMG="/tmp/dashboard.png"
# ──────────────────────────────────────────────────────────────────────────────

FBINK=""
if [ -x "/mnt/us/extensions/MRInstaller/bin/PW2/fbink" ]; then
    FBINK="/mnt/us/extensions/MRInstaller/bin/PW2/fbink"
elif command -v fbink >/dev/null 2>&1; then
    FBINK="$(command -v fbink)"
fi

cleanup() {
    echo "Restoring Kindle UI..."
    lipc-set-prop com.lab126.powerd preventScreenSaver 0 2>/dev/null
    /etc/init.d/framework start 2>/dev/null || start framework 2>/dev/null
    exit 0
}
trap cleanup INT TERM

echo "Starting Kindle Voyage Dashboard client..."
echo "Fetching from: $SERVER_URL every ${REFRESH_SEC}s"

# Prevent Kindle from going to screensaver while dashboard is running
lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null

# Pause the Kindle UI framework so it doesn't draw over our dashboard
/etc/init.d/framework stop 2>/dev/null || stop framework 2>/dev/null
sleep 2

# Clear screen initially
if [ -n "$FBINK" ]; then
    "$FBINK" -c -f -q
else
    eips -c
    eips -c
fi

COUNT=0
while true; do
    if wget -q -T 10 -O "$TMP_IMG" "$SERVER_URL"; then
        COUNT=$((COUNT + 1))
        if [ -n "$FBINK" ]; then
            if [ $((COUNT % FULL_REFRESH_EVERY)) -eq 0 ]; then
                "$FBINK" -g "file=$TMP_IMG" -f -q
            else
                "$FBINK" -g "file=$TMP_IMG" -q
            fi
        else
            if [ $((COUNT % FULL_REFRESH_EVERY)) -eq 0 ]; then
                eips -f -g "$TMP_IMG"
            else
                eips -g "$TMP_IMG"
            fi
        fi
    else
        echo "Failed to fetch $SERVER_URL, retrying in ${REFRESH_SEC}s..."
    fi
    sleep "$REFRESH_SEC"
done
