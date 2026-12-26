#!/bin/sh
# KUAL launcher for Kindle Voyage Fullscreen Desk Dashboard
# Smart 3-second change detection via /api/version (instant song/email/mute updates, fewer E-Ink redraws)
# Auto-sleep when PC is locked or shut down, Kindle battery reporting, Light/Dark themes.

LOG_FILE="/mnt/us/extensions/desk-dashboard/debug.log"
LOCK_FILE="/tmp/desk-dashboard.pid"

if [ "$1" = "stop" ]; then
    if [ -f "$LOCK_FILE" ]; then
        kill "$(cat "$LOCK_FILE")" 2>/dev/null
        rm -f "$LOCK_FILE"
    fi
    lipc-set-prop com.lab126.powerd preventScreenSaver 0 2>/dev/null
    eips -c 2>/dev/null
    exit 0
fi

if [ "$1" != "--worker" ]; then
    ROTATE="${1:-270}"
    THEME="${2:-light}"
    trap '' HUP
    nohup /bin/sh "$0" --worker "$ROTATE" "$THEME" > "$LOG_FILE" 2>&1 < /dev/null &
    exit 0
fi

ROTATE="${2:-270}"
THEME="${3:-light}"
PC_IP="192.168.68.59"
PORT="8080"
POLL_SEC=3
HEARTBEAT_SEC=45
SLEEP_POLL_SEC=60
FULL_REFRESH_EVERY=15
FAIL_SLEEP_THRESHOLD=15

BASE_IMG_URL="http://${PC_IP}:${PORT}/dashboard.png?rotate=${ROTATE}&theme=${THEME}"
BASE_VER_URL="http://${PC_IP}:${PORT}/api/version"
TMP_IMG="/tmp/dashboard.png"
TMP_HDR="/tmp/dashboard.hdr"

echo "=== Desk Dashboard (smart poll) starting at $(date) ==="
echo "Image URL: $BASE_IMG_URL"

if [ -f "$LOCK_FILE" ]; then
    OLD_PID="$(cat "$LOCK_FILE")"
    kill "$OLD_PID" 2>/dev/null
fi
echo $$ > "$LOCK_FILE"

FBINK=""
for candidate in \
    /mnt/us/extensions/MRInstaller/bin/PW2/fbink \
    /mnt/us/extensions/MRInstaller/bin/K5/fbink \
    /mnt/us/extensions/MRInstaller/bin/KHF/fbink \
    /usr/bin/fbink \
    /mnt/us/bin/fbink; do
    if [ -x "$candidate" ]; then
        FBINK="$candidate"
        break
    fi
done
echo "FBINK: ${FBINK:-none (using eips)}"

read_battery() {
    BAT="$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null | tr -cd '0-9')"
    if [ -z "$BAT" ] && command -v gasgauge-info >/dev/null 2>&1; then
        BAT="$(gasgauge-info -s 2>/dev/null | tr -cd '0-9')"
    fi
    CHG="$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null | tr -cd '0-9')"
    [ -z "$CHG" ] && CHG="0"
}

fetch_version() {
    rm -f "$TMP_HDR"
    read_battery
    VURL="$BASE_VER_URL"
    if [ -n "$BAT" ]; then
        VURL="${BASE_VER_URL}?bat=${BAT}&chg=${CHG}"
    fi
    if command -v curl >/dev/null 2>&1; then
        curl -fsS -D "$TMP_HDR" --connect-timeout 4 --max-time 6 "$VURL"
    else
        wget -q -O - "$VURL"
    fi
}

fetch_image() {
    read_battery
    IURL="$BASE_IMG_URL"
    if [ -n "$BAT" ]; then
        IURL="${BASE_IMG_URL}&bat=${BAT}&chg=${CHG}"
    fi
    if command -v curl >/dev/null 2>&1; then
        curl -fsS --connect-timeout 8 --max-time 15 -o "$TMP_IMG" "$IURL"
    else
        wget -q -O "$TMP_IMG" "$IURL"
    fi
}

set_prevent_sleep() {
    lipc-set-prop com.lab126.powerd preventScreenSaver "$1" 2>/dev/null
}

set_prevent_sleep 1
sleep 3

if [ -n "$FBINK" ]; then
    "$FBINK" -c -f -q
else
    eips -c
    eips -c
fi

COUNT=0
FAILS=0
ASLEEP=0
LAST_VER=""
IDLE_ELAPSED=0

while true; do
    CUR_VER="$(fetch_version 2>/dev/null)"
    if [ -n "$CUR_VER" ]; then
        FAILS=0
        PC_LOCKED=0
        if [ -f "$TMP_HDR" ] && grep -qi "X-Kindle-Sleep: 1" "$TMP_HDR"; then
            PC_LOCKED=1
        fi

        if [ "$PC_LOCKED" -eq 1 ]; then
            if [ "$ASLEEP" -eq 0 ]; then
                echo "$(date): PC locked -> allowing Kindle sleep"
                set_prevent_sleep 0
                ASLEEP=1
            fi
            sleep "$SLEEP_POLL_SEC"
            continue
        fi

        if [ "$ASLEEP" -eq 1 ]; then
            echo "$(date): PC active again -> resuming dashboard"
            set_prevent_sleep 1
            ASLEEP=0
            LAST_VER=""
        fi

        if [ "$CUR_VER" != "$LAST_VER" ] || [ "$IDLE_ELAPSED" -ge "$HEARTBEAT_SEC" ]; then
            if fetch_image && [ -s "$TMP_IMG" ]; then
                LAST_VER="$CUR_VER"
                IDLE_ELAPSED=0
                COUNT=$((COUNT + 1))
                echo "$(date): Render #$COUNT ver=$CUR_VER ($(wc -c < "$TMP_IMG") bytes)"
                if [ -n "$FBINK" ]; then
                    if [ $((COUNT % FULL_REFRESH_EVERY)) -eq 0 ]; then
                        "$FBINK" -g "file=$TMP_IMG" -f -q
                    else
                        "$FBINK" -g "file=$TMP_IMG" -q
                    fi
                else
                    if [ $((COUNT % FULL_REFRESH_EVERY)) -eq 0 ] || [ "$COUNT" -eq 1 ]; then
                        eips -f -g "$TMP_IMG"
                    else
                        eips -g "$TMP_IMG"
                    fi
                fi
            fi
        else
            IDLE_ELAPSED=$((IDLE_ELAPSED + POLL_SEC))
        fi
        sleep "$POLL_SEC"
    else
        FAILS=$((FAILS + 1))
        if [ "$FAILS" -ge "$FAIL_SLEEP_THRESHOLD" ]; then
            if [ "$ASLEEP" -eq 0 ]; then
                echo "$(date): PC unreachable -> allowing Kindle sleep"
                set_prevent_sleep 0
                ASLEEP=1
            fi
            sleep "$SLEEP_POLL_SEC"
        else
            sleep "$POLL_SEC"
        fi
    fi
done
