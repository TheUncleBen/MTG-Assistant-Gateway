#!/usr/bin/env bash
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PKG="$(tr -d '[:space:]' < "$ROOT/app/application-id.txt")"
KEY="mtg-PushTestKeyAbCdEfGhIjK"
printf %s "$KEY" | grep -Eqx "mtg-[A-Za-z0-9_-]{22}" || { echo "the test key is not one the app accepts"; exit 2; }
PORT=8443

if [ "${1:-}" = "--prepare" ]; then
  dir="$2"
  mkdir -p "$dir" "$ROOT/app/src/debug/res/xml" "$ROOT/app/src/debug/res/raw"
  openssl req -x509 -newkey rsa:2048 -nodes -keyout "$dir/ca.key" -out "$dir/ca.pem" -days 2 -subj "/CN=Push test CA" \
    -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign" 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -keyout "$dir/leaf.key" -out "$dir/leaf.csr" -subj "/CN=localhost" 2>/dev/null
  printf 'subjectAltName=DNS:localhost\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n' > "$dir/ext"
  openssl x509 -req -in "$dir/leaf.csr" -CA "$dir/ca.pem" -CAkey "$dir/ca.key" -CAcreateserial -out "$dir/leaf.pem" \
    -days 2 -extfile "$dir/ext" 2>/dev/null
  cp "$dir/ca.pem" "$ROOT/app/src/debug/res/raw/push_test_ca.pem"
  cat > "$ROOT/app/src/debug/res/xml/push_test_network.xml" <<'XML'
<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <debug-overrides>
        <trust-anchors>
            <certificates src="system" />
            <certificates src="@raw/push_test_ca" />
        </trust-anchors>
    </debug-overrides>
</network-security-config>
XML
  mkdir -p "$ROOT/app/src/debug/java/local/mtgassistantgateway/app"
  cat > "$ROOT/app/src/debug/java/local/mtgassistantgateway/app/PushTestHooks.kt" <<'KT'
package local.mtgassistantgateway.app

import android.app.ActivityManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Push tests only: removes the app's tasks, as removing it from Recents does. */
class PushTestHooks : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        context.getSystemService(ActivityManager::class.java).appTasks.forEach { it.finishAndRemoveTask() }
    }
}
KT
  cat > "$ROOT/app/src/debug/AndroidManifest.xml" <<'XML'
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application android:networkSecurityConfig="@xml/push_test_network">
        <receiver android:name="local.mtgassistantgateway.app.PushTestHooks" android:exported="true" />
    </application>
</manifest>
XML
  exit 0
fi

APK="$1"
OUT="$2"
CERTS="${PUSH_TEST_CERTS:-$OUT/certs}"
mkdir -p "$OUT"
FAILED=0
ctl() { curl -sS --cacert "$CERTS/ca.pem" "https://localhost:$PORT/control/$1" "${@:2}"; }
state() { ctl state | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
hits() { ctl state | python3 -c "import json,sys; print(json.load(sys.stdin)['pages'].get('$1', 0))"; }
top() { adb shell dumpsys activity activities 2>/dev/null | tr -d '\r' | grep -E 'topResumedActivity|mResumedActivity'; }
tap_text() {
  adb shell rm -f /sdcard/ui.xml
  adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1
  local at
  at=$(adb shell cat /sdcard/ui.xml | tr -d '\r' | python3 -c '
import re, sys
want = sys.argv[1]
for m in re.finditer(r"<node [^>]*>", sys.stdin.read()):
    n = m.group(0)
    t = re.search(r"text=\"([^\"]*)\"", n)
    d = re.search(r"content-desc=\"([^\"]*)\"", n)
    if want in ((t and t.group(1)) or "", (d and d.group(1)) or ""):
        b = re.search(r"bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]\"", n)
        print("%d %d" % ((int(b[1]) + int(b[3])) // 2, (int(b[2]) + int(b[4])) // 2))
        break' "$1")
  [ -n "$at" ] || return 1
  adb shell input tap $at
}
send() { ctl send -d "{\"id\":\"$1\",\"title\":\"$2\",\"message\":\"$3\",\"sequence_id\":\"${4:-}\",\"click\":\"https://localhost:$PORT/proposals\"}" >/dev/null; }
notes() { adb shell dumpsys notification --noredact 2>/dev/null | tr -d '\r'; }
in_front() { adb shell dumpsys window 2>/dev/null | tr -d '\r' | awk '/mCurrentFocus/ && !n++ { sub(/^ +/, ""); print }'; }
app_in_front() { in_front | grep -F "$PKG/" >/dev/null; }
app_stuck() { in_front | grep -E "Not Responding: $PKG" >/dev/null; }
answer_box() { app_stuck || tap_text Wait; }
clear_the_way() {
  app_in_front && return 0
  if app_stuck; then result "the app answers" no "$(in_front)"; return 1; fi
  echo "note: in front of the app: $(in_front)"
  until_ok 'app_in_front || { answer_box; sleep 2; app_in_front; }' 30
}
on_screen() {
  adb shell uiautomator dump /sdcard/ui.xml 2>&1 | tr -d '\r' | grep -i error
  adb shell cat /sdcard/ui.xml | tr -d '\r' | grep -oE '(text|content-desc)="[^"]+"' | head -n 20 | tr '\n' ' '
}
result() {
  if [ "$2" = ok ]; then echo "PASS  $1"; return; fi
  echo "FAIL  $1: $3"
  echo "      in front: $(in_front)"
  echo "      on the screen: $(on_screen)"
  echo "      the phone's own errors: $(adb logcat -d 2>/dev/null | tr -d '\r' | grep -E 'ANR in|FATAL EXCEPTION|has died|CameraDevice.*rror' | tail -n 8 | cut -c1-200 | tr '\n' ';')"
  FAILED=1
}
shot() { adb exec-out screencap -p > "$OUT/$1.png" 2>/dev/null || true; }
DELIVER=150
RECOVER=$DELIVER
until_ok() { local t=0; until eval "$1" >/dev/null 2>&1; do [ "$t" -ge "$2" ] && return 1; sleep 2; t=$((t + 2)); done; return 0; }
shows() { notes | grep -F "$1" >/dev/null; }
running() { adb shell dumpsys activity services "$PKG" 2>/dev/null | grep NotifyService >/dev/null; }
prefs() { adb shell run-as "$PKG" cat shared_prefs/mtgassistant.xml 2>/dev/null | tr -d '\r'; }
key_stored() { prefs | grep -F "<string name=\"push_key\">$KEY</string>" >/dev/null; }
recents_tasks() {
  adb shell dumpsys activity recents 2>/dev/null | tr -d '\r' | python3 -c '
import re, sys
pkg = sys.argv[1]
tasks, cur, depth = [], None, 0
for line in sys.stdin.read().splitlines():
    indent = len(line) - len(line.lstrip())
    if re.match(r"\s*\* Recent #", line):
        cur, depth = [line], indent
        tasks.append(cur)
    elif cur is not None and line.strip() and indent > depth:
        cur.append(line)
    elif line.strip():
        cur = None
for t in tasks:
    own = "\n".join(t)
    p = re.escape(pkg)
    hit = next((l.strip() for l in t if re.search(r"realActivity=\{?" + p + r"/|\bA=\d+:" + p + r"(?=[\s}])|\bI=\{?" + p + "/", l)), None)
    if hit is None or re.search(r"inRecents=false|isAvailable=false|excludeFromRecents|mHidden=true|hidden=true", own):
        continue
    flags = " ".join(sorted(set(re.findall(r"\b(?:inRecents|isAvailable|mHidden|hidden)=\w+", own))))
    print(t[0].strip() + ("  [" + flags + "]" if flags else "") + "  matched: " + hit)' "$PKG"
}
in_recents() { [ -n "$(recents_tasks)" ]; }
recents_headers() {
  adb shell dumpsys activity recents 2>/dev/null | tr -d '\r' | tee "$OUT/recents.txt" | grep '\* Recent #' | sed 's/^ *//' | tr '\n' ';'
}
connected() { [ "$(state connections)" -ge 1 ]; }
boot() {
  timeout "${PUSH_TEST_BOOT_WAIT:-240}" adb wait-for-device || return 1
  until_ok '[ "$(timeout 10 adb shell getprop sys.boot_completed | tr -d "\r")" = 1 ]' 300 || return 1
  adb reverse "tcp:$PORT" "tcp:$PORT"
}
boot_after_reboot() {
  boot && return 0
  { echo "first wait failed at $(date -u +%T)"; adb devices -l; } >> "$OUT/reboot.txt" 2>&1
  timeout 20 adb kill-server >/dev/null 2>&1
  timeout 20 adb start-server >/dev/null 2>&1
  PUSH_TEST_BOOT_WAIT=$(( ${PUSH_TEST_BOOT_WAIT:-240} * 3 / 2 )) boot && return 0
  { echo "second wait failed at $(date -u +%T)"; adb devices -l; } >> "$OUT/reboot.txt" 2>&1
  return 1
}

PUSH_TEST_KEY="$KEY" PUSH_TEST_KEEPALIVE=5 PUSH_TEST_STATIC="$ROOT/../src/mtg_gateway/static" python3 "$HERE/push_test_gateway.py" "$CERTS/leaf.pem" "$CERTS/leaf.key" "$PORT" \
  > "$OUT/gateway.log" 2>&1 &
GW=$!
trap 'kill $GW 2>/dev/null; timeout 30 adb logcat -d > "$OUT/logcat.txt" 2>/dev/null' EXIT
sleep 1
boot || { echo "FAIL  start: the emulator did not start"; exit 1; }

adb install -r "$APK" >/dev/null
for size in phone:1080x2400 fold344:903x2092 fold673:1767x2208; do
  name=${size%%:*}
  adb shell wm size "${size#*:}"; adb shell wm density 420
  adb shell input keyevent KEYCODE_HOME; sleep 2
  adb shell input swipe 500 1800 500 300 300; sleep 2
  adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1
  icon=$(adb shell cat /sdcard/ui.xml | tr -d '\r' | python3 -c '
import re, sys
m = re.search(r"text=\"MTG Gateway\"[^>]*bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]\"", sys.stdin.read())
print("%d %d" % ((int(m[1]) + int(m[3])) // 2, (int(m[2]) + int(m[4])) // 2) if m else "")')
  shot "launcher-$name"
  if [ -n "$icon" ]; then
    set -- $icon
    adb shell input swipe "$1" "$2" "$1" "$2" 1200; sleep 2
    shot "launcher-$name-shortcuts"
    adb shell input keyevent KEYCODE_BACK
  else
    echo "note: MTG Gateway not found in the app drawer at $name (see launcher-$name.png)"
  fi
done
adb shell wm size reset; adb shell wm density reset
adb shell input keyevent KEYCODE_HOME

adb install -r "$APK" >/dev/null
adb shell pm grant "$PKG" android.permission.POST_NOTIFICATIONS
adb shell dumpsys deviceidle whitelist "+$PKG" >/dev/null
adb shell "run-as $PKG sh -c 'mkdir -p shared_prefs && cat > shared_prefs/mtgassistant.xml'" <<XML
<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
    <string name="gateway_origin">https://localhost:$PORT</string>
    <string name="push_key">$KEY</string>
</map>
XML
if key_stored && prefs | grep -F "<string name=\"gateway_origin\">https://localhost:$PORT</string>" >/dev/null; then
  result "set up with the key and the gateway address" ok
else
  result "set up with the key and the gateway address" no "the app's settings file was not written"
  echo "stopping: every scenario after this needs them"; exit 1
fi
adb shell am start -W -n "$PKG/local.mtgassistantgateway.app.MainActivity" >/dev/null; sleep 3
adb shell input keyevent KEYCODE_HOME
if until_ok connected 60; then result "connects with the key" ok; else result "connects with the key" no "no connection"; fi
if until_ok 'shows "Always connected"' 30; then result "quiet Always connected notification" ok; else result "quiet Always connected notification" no "not in dumpsys"; fi
shot 01-connected

adb shell monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1; sleep 4
adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1
fab=$(adb shell cat /sdcard/ui.xml | tr -d '\r' | python3 -c '
import re, sys
m = re.search(r"content-desc=\"Menu\"[^>]*bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]\"", sys.stdin.read())
print("%d %d" % ((int(m[1]) + int(m[3])) // 2, (int(m[2]) + int(m[4])) // 2) if m else "")')
if [ -n "$fab" ]; then
  set -- $fab
  adb shell input tap "$1" "$2"; sleep 2
  shot app-menu
  adb shell input keyevent KEYCODE_BACK
else
  echo "note: the app's Menu button was not found; it shows only over pages that are not the gateway's (see 01-connected.png)"
fi
adb shell input keyevent KEYCODE_HOME

before=$(state connects)
ctl stall -d '{}' >/dev/null
send m000AbCdEf "While stalled" "Sent on a stalled connection"
if until_ok '[ "$(state connects)" -gt '"$before"' ] && shows "While stalled"' "$RECOVER" &&
  [ "$(state last_since)" != None ]; then
  result "a stalled connection loses nothing" ok
else
  result "a stalled connection loses nothing" no "not shown after connecting again (since: $(state last_since))"
fi

send m001AbCdEf "Test one" "The first message"
if until_ok 'shows "Test one"' "$DELIVER"; then result "a message shows" ok; else result "a message shows" no "not posted"; fi
shot 02-message

send m002AbCdEf "1 change to Atraxa is waiting for you" "Open it." deck-42
if ! until_ok 'shows "1 change to Atraxa is waiting for you"' "$DELIVER"; then
  result "a deck's message is replaced" no "the deck's first message never showed"
else
  send m003AbCdEf "2 changes to Atraxa are waiting for you" "Open it." deck-42
  if until_ok 'shows "2 changes to Atraxa are waiting for you" && ! shows "1 change to Atraxa is waiting for you"' "$DELIVER"; then
    result "a deck's message is replaced" ok
  else
    result "a deck's message is replaced" no "both or neither in dumpsys"
  fi
fi
shot 03-grouped
if ! shows "2 changes to Atraxa are waiting for you"; then
  result "a withdrawn message goes" no "the deck's message was not shown to begin with"
else
  ctl delete -d '{"sequence_id":"deck-42"}' >/dev/null
  if until_ok '! shows "2 changes to Atraxa are waiting for you"' "$DELIVER"; then result "a withdrawn message goes" ok; else result "a withdrawn message goes" no "still shown"; fi
fi

adb shell am start -W -n "$PKG/local.mtgassistantgateway.app.MainActivity" >/dev/null
sleep 3
in_recents_before=no; until_ok in_recents 10 && in_recents_before=yes
size=$(adb shell wm size | tr -d '\r' | awk '{print $NF}')
w=${size%x*}; h=${size#*x}
how="swipe"
for _ in 1 2 3; do
  adb shell input keyevent KEYCODE_APP_SWITCH
  sleep 3
  shot recents
  adb shell input swipe $((w / 2)) $((h * 6 / 10)) $((w / 2)) $((h / 20)) 200
  until_ok '! in_recents' 6 && break
done
if in_recents; then
  echo "note: still in Recents after the swipes: $(recents_tasks | tr '\n' ';')"
  how="test hook (not a launcher swipe)"
  adb shell input keyevent KEYCODE_HOME
  adb shell am broadcast -n "$PKG/local.mtgassistantgateway.app.PushTestHooks" >/dev/null
fi
adb shell input keyevent KEYCODE_HOME
send m004AbCdEf "After swipe" "Still here"
if [ "$in_recents_before" = no ]; then
  result "swiped away from Recents" no "the app was not in Recents to begin with; tasks listed: $(recents_headers)"
elif ! until_ok '! in_recents' 10; then
  result "swiped away from Recents" no "the app was still in Recents after the $how: $(recents_tasks | tr '\n' ';')"
elif running && until_ok 'shows "After swipe"' "$DELIVER"; then
  result "swiped away from Recents (removed by $how)" ok
else
  result "swiped away from Recents" no "service gone or message missing"
fi

adb shell cmd statusbar expand-notifications
sleep 2
adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1
bounds=$(adb shell cat /sdcard/ui.xml | tr -d '\r' | python3 -c '
import re, sys
x = sys.stdin.read()
m = re.search(r"text=\"Always connected\"[^>]*bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]\"", x)
print(" ".join(m.groups()) if m else "")')
if [ -n "$bounds" ]; then
  set -- $bounds
  adb shell input swipe "$1" $((($2 + $4) / 2)) "$w" $((($2 + $4) / 2)) 300
fi
adb shell cmd statusbar collapse
send m005AbCdEf "After dismiss" "Still here"
if [ -z "$bounds" ]; then
  result "ongoing notification dismissed" no "the Always connected notification was not found to swipe away"
elif running && until_ok 'shows "After dismiss"' "$DELIVER"; then
  result "ongoing notification dismissed" ok
else
  result "ongoing notification dismissed" no "service gone or message missing (swipe target found: ${bounds:-no})"
fi

adb shell dumpsys battery unplug
adb shell dumpsys deviceidle force-idle >/dev/null
if [ "$(adb shell dumpsys deviceidle get deep | tr -d '\r')" != IDLE ]; then
  result "Doze" no "the phone did not go idle"
else
  send m006AbCdEf "In Doze" "Arrived while idle"
  if until_ok 'shows "In Doze"' 60; then result "Doze" ok; else result "Doze" no "not delivered while idle"; fi
fi
adb shell dumpsys deviceidle unforce >/dev/null
adb shell dumpsys battery reset

before=$(state connects)
adb install -r "$APK" >/dev/null
if until_ok '[ "$(state connects)" -gt '"$before"' ] && connected' 90; then result "after an app update" ok; else result "after an app update" no "no new connection"; fi
send m007AbCdEf "After update" "Still here"
if until_ok 'shows "After update"' "$DELIVER"; then result "message after an update" ok; else result "message after an update" no "missing"; fi

before=$(state connects)
adb reboot
if ! boot_after_reboot; then
  result "after a reboot" no "the emulator did not come back from the reboot"
  exit 1
fi
if until_ok '[ "$(state connects)" -gt '"$before"' ] && connected' 180; then result "after a reboot" ok; else result "after a reboot" no "no connection after boot"; fi
send m008AbCdEf "After reboot" "Still here"
if until_ok 'shows "After reboot"' "$DELIVER"; then result "message after a reboot" ok; else result "message after a reboot" no "missing"; fi
shot 04-after-reboot

adb shell svc wifi disable; adb shell svc data disable
adb reverse --remove "tcp:$PORT"
ctl drop -d '{}' >/dev/null
if ! until_ok '[ "$(state connections)" -eq 0 ]' 30; then
  result "missed while offline" no "the app stayed connected"
else
  send m009AbCdEf "While offline" "Missed"
  adb reverse "tcp:$PORT" "tcp:$PORT"
  adb shell svc wifi enable; adb shell svc data enable
  if until_ok 'shows "While offline"' 120 && [ "$(state last_since)" != None ]; then
    result "missed while offline" ok
  else
    result "missed while offline" no "not caught up"
  fi
fi
adb reverse "tcp:$PORT" "tcp:$PORT" 2>/dev/null

until_ok connected 60
was_running=no; running && connected && was_running=yes
adb shell am force-stop "$PKG"
sleep 5
if [ "$was_running" = no ]; then
  result "stopped stays stopped" no "the service was not running and connected before Stop"
elif ! running && until_ok '[ "$(state connections)" -eq 0 ]' 30; then result "stopped stays stopped" ok; else result "stopped stays stopped" no "still running"; fi
adb shell am start -W -n "$PKG/local.mtgassistantgateway.app.MainActivity" >/dev/null
if until_ok connected 60; then result "opening the app starts it again" ok; else result "opening the app starts it again" no "no connection"; fi

if ! key_stored || ! running; then
  result "stops when switched off" no "the key was not stored or the service not running before the switch-off"
elif ctl refuse -d '{"status":403,"error":"off"}' >/dev/null && until_ok '! running' 120 && ! key_stored; then
  result "stops when switched off" ok
else
  result "stops when switched off" no "still running or key kept"
fi
shot 05-end

adb shell pm grant "$PKG" android.permission.CAMERA
app() { adb shell am start -W -n "$PKG/local.mtgassistantgateway.app.MainActivity" >/dev/null; sleep 4; clear_the_way; }
menu() {
  if ! until_ok "tap_text '$1'" 20; then result "menu: $1" no "there is no such button to tap (the page saw: $(state seen))"
  elif until_ok "$2" 15; then result "menu: $1" ok
  else result "menu: $1" no "the tap did nothing: $3 (the page saw: $(state seen))"; fi
}
app
before=$(hits /)
menu "Reload" '[ "$(hits /)" -gt '"$before"' ]' "no new page load"
sleep 2
clear_the_way
before=$(hits /)
adb shell input swipe $((w / 2)) $((h * 3 / 10)) $((w / 2)) $((h * 8 / 10)) 600
if until_ok '[ "$(hits /)" -gt '"$before"' ]' 15; then result "pulling the page down reloads it" ok; else result "pulling the page down reloads it" no "no new page load"; fi
sleep 2
clear_the_way
adb shell input tap $((w / 2)) $((h * 8 / 10))
sleep 1
adb shell input keyevent KEYCODE_A
until_ok 'state key | grep "^key=a&"' 10
letter=$(state key)
before=$(hits /)
keys=$(state keys)
adb shell input keyevent KEYCODE_REFRESH
sleep 5
if ! app_in_front; then result "a keyboard's refresh key leaves the page alone" no "the app was not in front to get the key"
elif [ "${letter#key=a&}" = "$letter" ]; then result "a keyboard's refresh key leaves the page alone" no "the page did not get the letter A before it (it got: $letter)"
elif [ "$(state keys)" -eq "$keys" ]; then result "a keyboard's refresh key leaves the page alone" no "the page never got the key"
elif [ "$(state keys)" -ne $((keys + 1)) ] || ! state key | grep -E '^key=(BrowserRefresh|Unidentified)&' >/dev/null; then result "a keyboard's refresh key leaves the page alone" no "the page got another key ($(state key))"
elif [ "$(hits /)" -eq "$before" ]; then result "a keyboard's refresh key leaves the page alone (the page got: $(state key))" ok; else result "a keyboard's refresh key leaves the page alone" no "the page was loaded again"; fi
before=$(hits /scan)
menu "Scan cards" '[ "$(hits /scan)" -gt '"$before"' ]' "the scan page was not opened"
sleep 3
shot menu-scan
clear_the_way
if until_ok 'if app_in_front; then tap_text Shoot; else answer_box; fi; sleep 3; state photo | grep -E "^w=[0-9]+&h=[0-9]+&colors=([2-9]|[1-9][0-9]+)$"' 30; then
  result "the app's camera hands the page a photo ($(state photo))" ok
else
  result "the app's camera hands the page a photo" no "none reached the page"
fi
shot camera-photo
adb shell input keyevent KEYCODE_BACK; sleep 1
adb shell am force-stop "$PKG"; app
menu "Change gateway" 'top | grep SetupActivity >/dev/null' "the setup screen did not open"
shot menu-change-gateway

echo "battery: a 24 hour battery test needs a real phone; not run here."
exit "$FAILED"
