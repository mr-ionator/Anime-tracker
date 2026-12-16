#!/bin/bash
# Opens the app on a virtual phone: starts the server and emulator if needed, builds and installs the app.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/android/env.sh"
SDK="$ANDROID_HOME"
ADB="$SDK/platform-tools/adb"
APK="$ROOT/android/app/build/outputs/apk/debug/app-debug.apk"

if ! curl -s -m 3 localhost:8000/api/health >/dev/null; then
  (cd "$ROOT/backend" && nohup .venv/bin/uvicorn app.main:app --port 8000 >/tmp/anime-tracker.log 2>&1 &)
  echo "Started the server."
fi

# A phone that is still booting may not be visible to adb yet, so check the process too.
if ! "$ADB" get-state >/dev/null 2>&1 && ! pgrep -f "qemu-system.* -avd animetracker" >/dev/null; then
  nohup "$SDK/emulator/emulator" -avd animetracker -no-audio -no-boot-anim \
    -gpu swiftshader_indirect >/tmp/anime-emulator.log 2>&1 &
  sleep 5
  kill -0 $! 2>/dev/null || { tail -20 /tmp/anime-emulator.log; echo "The emulator stopped."; exit 1; }
fi

echo "Waiting for the phone to boot..."
timeout 180 "$ADB" wait-for-device shell 'while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 2; done' ||
  { echo "The phone did not boot. See /tmp/anime-emulator.log"; exit 1; }
# Lets the phone reach this computer as "localhost", which sign-in redirects rely on.
"$ADB" reverse tcp:8000 tcp:8000 >/dev/null
(cd "$ROOT/android" && "$GRADLE" assembleDebug -q)
"$ADB" install -r "$APK" >/dev/null
"$ADB" shell am start -n io.github.mrionator.animetracker/.MainActivity >/dev/null
echo "Ready."
