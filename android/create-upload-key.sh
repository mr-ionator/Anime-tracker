#!/bin/bash
# Run once. Creates the key that proves uploads to Google Play come from you.
# You choose the password; nothing stores it.
set -e
source "$(dirname "$0")/env.sh"
[ -e "$KEYSTORE" ] && { echo "$KEYSTORE already exists; keeping it."; exit 1; }
mkdir -p "$(dirname "$KEYSTORE")"
"$JAVA_HOME/bin/keytool" -genkeypair -keystore "$KEYSTORE" -alias upload -keyalg RSA -keysize 4096 -validity 10000
echo
echo "Created $KEYSTORE. Back it up, together with its password, somewhere safe."
