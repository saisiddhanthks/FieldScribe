#!/bin/sh
# Builds mobile/build/FieldScribe-Android.apk with the Android tools from the Debian/Ubuntu archive:
#   apt-get install aapt apksigner zipalign dalvik-exchange android-sdk-platform-23 default-jdk-headless
# Needs mobile/build/www (see mobile/build.py). Signing: KEYSTORE and KEYPASS. Use the same key for every release, or phones refuse the update.
set -e
cd "$(dirname "$0")"
JAR=${ANDROID_JAR:-/usr/lib/android-sdk/platforms/android-23/android.jar}
W=$(mktemp -d); OUT=../build
mkdir -p "$W/classes" "$W/assets" "$W/gen"
cp -r $OUT/www "$W/assets/www"
aapt package -f -m -J "$W/gen" -M AndroidManifest.xml -S res -I "$JAR"
javac -nowarn -source 8 -target 8 -bootclasspath "$JAR" -d "$W/classes" "$W"/gen/in/fieldscribe/app/R.java src/in/fieldscribe/app/*.java
dalvik-exchange --dex --min-sdk-version=26 --output="$W/classes.dex" "$W/classes"
aapt package -f -M AndroidManifest.xml -S res -A "$W/assets" -I "$JAR" -0 bin -0 zip -0 whl -0 onnx \
  --min-sdk-version 29 --target-sdk-version 34 --version-code "${VERSION_CODE:-40000}" --version-name "${VERSION_NAME:-4.0.0}" -F "$W/a.apk"
(cd "$W" && aapt add a.apk classes.dex >/dev/null)
zipalign -f -p 4 "$W/a.apk" "$W/b.apk"
apksigner sign --ks "$KEYSTORE" --ks-pass env:KEYPASS --min-sdk-version 29 --out $OUT/FieldScribe-Android.apk "$W/b.apk"
apksigner verify --min-sdk-version 29 --print-certs $OUT/FieldScribe-Android.apk | head -3
aapt dump badging $OUT/FieldScribe-Android.apk | grep -E "^package|sdkVersion|targetSdk|uses-permission|launchable|application:"
ls -la $OUT/FieldScribe-Android.apk
