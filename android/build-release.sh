#!/bin/bash
# usage: android/build-release.sh https://your.domain
# Builds the signed bundle to upload to the Google Play Console.
set -e
URL="$1"
[[ $URL == https://* ]] || { echo "usage: $0 https://your.domain"; exit 1; }
cd "$(dirname "$0")"
source ./env.sh
[ -e "$KEYSTORE" ] || { echo "No upload key. Run android/create-upload-key.sh first."; exit 1; }
read -rsp "Upload key password: " ANDROID_KEYSTORE_PASSWORD; echo
export ANDROID_KEYSTORE="$KEYSTORE" ANDROID_KEYSTORE_PASSWORD
export VERSION_CODE="$(git rev-list --count HEAD)"
"$GRADLE" --no-daemon bundleRelease -PserverUrl="$URL"
echo "Upload this file: android/app/build/outputs/bundle/release/app-release.aab"
