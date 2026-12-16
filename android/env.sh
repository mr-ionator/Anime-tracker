# Sourced by the scripts here: finds Java, the Android SDK and Gradle.
export JAVA_HOME="${JAVA_HOME:-$HOME/.local/opt/jdk17}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/.local/opt/android-sdk}"
GRADLE="$(command -v gradle || echo "$HOME/.local/opt/gradle-8.13/bin/gradle")"
KEYSTORE="${ANDROID_KEYSTORE:-$HOME/.android/anime-tracker-upload.jks}"
