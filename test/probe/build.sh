#!/bin/bash
# build.sh OUTDIR: "Probe A" and "Probe B" (identical) and the screen reader "look", signed with a throwaway key
set -euo pipefail
out=$(realpath -m "$1"); mkdir -p "$out"; cd "$(dirname "$0")"; w=$(mktemp -d)
sdk=${ANDROID_HOME:-$HOME/Android/Sdk}; bt=$(ls -d "$sdk"/build-tools/3[4-6].*/ | sort -V | tail -1); jar=$(ls "$sdk"/platforms/android-3[4-6]/android.jar | sort -V | tail -1)
javac --release 11 -nowarn -cp "$jar" -d "$w/c" Probe.java Look.java
"${bt}d8" --release --min-api 26 --lib "$jar" --output "$w" $(find "$w/c" -name '*.class')
keytool -genkeypair -keystore "$w/k" -storepass testing -keypass testing -alias a -dname CN=probe -keyalg RSA -validity 9999 2>/dev/null
for x in a b look; do
  cat > "$w/AndroidManifest.xml" <<X
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.ghostmann.probe.$x"><uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/>
<uses-permission android:name="android.permission.INTERNET"/><instrumentation android:name="probe.Look" android:targetPackage="com.ghostmann.probe.$x"/><application android:label="Probe ${x^^}" android:usesCleartextTraffic="true"><activity android:name="probe.Probe" android:exported="true">
<intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>
X
  "${bt}aapt2" link -I "$jar" --manifest "$w/AndroidManifest.xml" -o "$w/$x.apk"
  (cd "$w" && zip -qj "$x.apk" classes.dex)
  "${bt}zipalign" -f 4 "$w/$x.apk" "$out/probe-$x.apk"
  "${bt}apksigner" sign --v4-signing-enabled false --ks "$w/k" --ks-pass pass:testing "$out/probe-$x.apk"
done
ls "$out"/probe-*.apk
