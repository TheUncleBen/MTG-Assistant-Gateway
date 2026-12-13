#!/usr/bin/env bash
# Builds the MTG Assistant Gateway Android app with Gradle and the Android SDK.
#
# With Android Studio installed, open android/ instead. Without it, this script fetches Google's
# command-line tools into android/.tools/sdk (about 200 MB with the platform and build tools) and
# accepts the SDK licences on your behalf (https://developer.android.com/studio/terms), then runs the
# Gradle wrapper, which downloads Gradle itself and the AndroidX libraries on first use.
#
# Usage:
#   android/scripts/build.sh debug                 -> android/out/mtg-assistant-gateway-debug.apk
#   android/scripts/build.sh release               -> android/out/mtg-assistant-gateway-release.apk + .aab,
#                                                     signed with $RELEASE_KEYSTORE / $RELEASE_KEY_ALIAS
#                                                     ($RELEASE_STORE_PASS, $RELEASE_KEY_PASS)
#   android/scripts/build.sh release --throwaway   -> same, signed with a fresh throwaway key written to
#                                                     android/out/throwaway.keystore (sideloading only)
#
# App Links: set APP_LINKS_HOST=mtg.example.com to build the applinks flavor, which claims https links
# to that one gateway (docs/ANDROID.md, "App Links"). Unset, the plain flavor is built.
# UPDATE_REPO= (empty) builds an app that never looks for updates (docs/ANDROID.md, "Updates").
#
# Prerequisites: a JDK (17 or newer), curl, unzip, and keytool from the JDK for --throwaway.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="$ROOT/out"
NAME="mtg-assistant-gateway"

MODE="${1:-debug}"
THROWAWAY=0
[ "${2:-}" = "--throwaway" ] && THROWAWAY=1
case "$MODE" in debug|release) ;; *) echo "usage: $0 debug|release [--throwaway]" >&2; exit 2;; esac

log() { printf '\n==> %s\n' "$*"; }
# push-test.sh --prepare writes a debug-only test hook (an exported receiver) into app/src/debug; a
# release is never built from a tree that has it.
if [ "$MODE" = "release" ] && [ -e "$ROOT/app/src/debug" ]; then
  echo "android/app/src/debug exists (push-test.sh --prepare writes it): remove it before a release build" >&2
  exit 1
fi
need() { command -v "$1" >/dev/null 2>&1 || { echo "missing tool: $1 ($2)" >&2; exit 1; }; }
need java "install a JDK, 17 or newer"
need curl "install curl"
need unzip "install unzip"

# ---- the Android SDK ---------------------------------------------------------------------------
# Pinned command-line tools; the checksum was taken when first fetched and a mismatch stops the build.
CLT_URL="https://dl.google.com/android/repository/commandlinetools-linux-13114758_latest.zip"
CLT_SHA="7ec965280a073311c339e571cd5de778b9975026cfcbe79f2b1cdcb1e15317ee"
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [ -z "$SDK" ] && [ -f "$ROOT/local.properties" ]; then
  SDK="$(sed -n 's/^sdk\.dir=//p' "$ROOT/local.properties" | head -1)"
fi
if [ -z "$SDK" ] || [ ! -d "$SDK" ]; then
  SDK="$ROOT/.tools/sdk"
  if [ ! -x "$SDK/cmdline-tools/latest/bin/sdkmanager" ]; then
    log "Downloading the Android command-line tools"
    mkdir -p "$SDK/cmdline-tools"
    curl -fsSL --retry 3 -o "$SDK/clt.zip" "$CLT_URL"
    echo "$CLT_SHA  $SDK/clt.zip" | sha256sum -c --quiet - || { echo "checksum mismatch for $CLT_URL" >&2; rm -f "$SDK/clt.zip"; exit 1; }
    rm -rf "$SDK/cmdline-tools/latest" "$SDK/clt-unpack"
    unzip -q "$SDK/clt.zip" -d "$SDK/clt-unpack"
    mv "$SDK/clt-unpack/cmdline-tools" "$SDK/cmdline-tools/latest"
    rm -rf "$SDK/clt-unpack" "$SDK/clt.zip"
    log "Accepting the Android SDK licences and installing platform 36 and build tools"
    yes | "$SDK/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$SDK" --licenses >/dev/null 2>&1 || true
    "$SDK/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$SDK" "platforms;android-36" "build-tools;36.0.0" >/dev/null
  fi
fi
export ANDROID_HOME="$SDK"
unset ANDROID_SDK_ROOT

# ---- Gradle ------------------------------------------------------------------------------------
FLAVOR=plain
GRADLE_ARGS=()
if [ -n "${APP_LINKS_HOST:-}" ]; then
  FLAVOR=applinks
  GRADLE_ARGS+=("-PappLinksHost=$APP_LINKS_HOST")
fi
# UPDATE_REPO=owner/name leaves the app's update check on (it asks the gateway, not GitHub); set but
# empty: no update check. See docs/ANDROID.md, "Updates".
if [ -n "${UPDATE_REPO+x}" ]; then
  GRADLE_ARGS+=("-PupdateRepo=$UPDATE_REPO")
fi
Flavor="$(tr '[:lower:]' '[:upper:]' <<< "${FLAVOR:0:1}")${FLAVOR:1}"
mkdir -p "$OUT"

if [ "$MODE" = "debug" ]; then
  log "Building the debug APK ($FLAVOR)"
  (cd "$ROOT" && ./gradlew -q ${GRADLE_ARGS[@]+"${GRADLE_ARGS[@]}"} ":app:assemble${Flavor}Debug")
  cp "$ROOT/app/build/outputs/apk/$FLAVOR/debug/app-$FLAVOR-debug.apk" "$OUT/$NAME-debug.apk"
  log "Done: $OUT/$NAME-debug.apk"
  exit 0
fi

# ---- release -----------------------------------------------------------------------------------
if [ "$THROWAWAY" = 1 ]; then
  need keytool "install a JDK"
  KS="$OUT/throwaway.keystore"; ALIAS=throwaway; STOREPASS="throwaway-$(date +%s)"; KEYPASS="$STOREPASS"
  rm -f "$KS"
  log "Creating a throwaway release key (sideloading only; never publish with it)"
  SIGN_STORE_PASS="$STOREPASS" SIGN_KEY_PASS="$KEYPASS" \
  keytool -genkeypair -keystore "$KS" -storepass:env SIGN_STORE_PASS -keypass:env SIGN_KEY_PASS -alias "$ALIAS" \
    -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=MTG Assistant Gateway throwaway,O=MTG Assistant Gateway,C=US" >/dev/null 2>&1
  echo "$STOREPASS" > "$OUT/throwaway.keystore.password"
  export RELEASE_KEYSTORE="$KS" RELEASE_KEY_ALIAS="$ALIAS" RELEASE_STORE_PASS="$STOREPASS" RELEASE_KEY_PASS="$KEYPASS"
  unset SIGN_STORE_PASS SIGN_KEY_PASS
else
  : "${RELEASE_KEYSTORE:?set RELEASE_KEYSTORE to your release keystore (or pass --throwaway)}"
  : "${RELEASE_KEY_ALIAS:?set RELEASE_KEY_ALIAS}"
  : "${RELEASE_STORE_PASS:?set RELEASE_STORE_PASS}"
  export RELEASE_KEYSTORE RELEASE_KEY_ALIAS RELEASE_STORE_PASS RELEASE_KEY_PASS="${RELEASE_KEY_PASS:-$RELEASE_STORE_PASS}"
fi
[ -f "$RELEASE_KEYSTORE" ] || { echo "keystore not found: $RELEASE_KEYSTORE" >&2; exit 1; }
RELEASE_KEYSTORE="$(cd "$(dirname "$RELEASE_KEYSTORE")" && pwd)/$(basename "$RELEASE_KEYSTORE")" # Gradle resolves relative paths against its own project dir

log "Building and signing the release APK and app bundle ($FLAVOR)"
(cd "$ROOT" && ./gradlew -q ${GRADLE_ARGS[@]+"${GRADLE_ARGS[@]}"} ":app:assemble${Flavor}Release" ":app:bundle${Flavor}Release")
"$HERE/check-release-manifest.sh" "$ROOT/app/build" "$FLAVOR"
cp "$ROOT/app/build/outputs/apk/$FLAVOR/release/app-$FLAVOR-release.apk" "$OUT/$NAME-release.apk"
cp "$ROOT/app/build/outputs/bundle/${FLAVOR}Release/app-$FLAVOR-release.aab" "$OUT/$NAME-release.aab"
APKSIGNER="$(ls -d "$ANDROID_HOME"/build-tools/*/apksigner 2>/dev/null | sort -V | tail -1)"
[ -n "$APKSIGNER" ] || { echo "apksigner not found under $ANDROID_HOME/build-tools" >&2; exit 1; }
"$APKSIGNER" verify --min-sdk-version 29 "$OUT/$NAME-release.apk"
# The signing certificate's SHA-256, which the gateway's /app page and the release notes show so people
# can check who signed what they download (docs/ANDROID.md, section 1). It is the SHA-256 of the
# certificate in the keystore Gradle signed with; apksigner must then report the same digest for the APK.
# apksigner's wording changes between build-tools versions, so only the digest itself is matched.
need keytool "install a JDK"
CERT_DER="$OUT/signing-cert.der"
rm -f "$CERT_DER"
keytool -exportcert -keystore "$RELEASE_KEYSTORE" -storepass:env RELEASE_STORE_PASS -alias "$RELEASE_KEY_ALIAS" \
  -file "$CERT_DER" >/dev/null 2>&1 && [ -s "$CERT_DER" ] \
  || { echo "could not read the signing certificate from the keystore (alias $RELEASE_KEY_ALIAS)" >&2; exit 1; }
CERT_SHA="$(sha256sum "$CERT_DER" | cut -d' ' -f1)"
rm -f "$CERT_DER"
APK_CERTS="$("$APKSIGNER" verify --print-certs "$OUT/$NAME-release.apk" | tr -d ':' | tr '[:upper:]' '[:lower:]')"
case "$APK_CERTS" in
  *"$CERT_SHA"*) ;;
  *) echo "apksigner does not report the keystore's certificate (SHA-256 $CERT_SHA) for the APK:" >&2
     printf '%s\n' "$APK_CERTS" | grep 'sha-256' >&2 || true
     exit 1;;
esac
log "Signed APK: $OUT/$NAME-release.apk"

# Metadata the gateway's /app page shows next to the download (see src/mtg_gateway/app_page.py).
VERSION_NAME="$(head -1 "$ROOT/../VERSION" | tr -d '[:space:]')"
VERSION_CODE="$(python3 "$ROOT/../scripts/release_version.py" code)"
AAPT2="$(ls -d "$ANDROID_HOME"/build-tools/*/aapt2 2>/dev/null | sort -V | tail -1)"
[ -n "$AAPT2" ] || { echo "aapt2 not found under $ANDROID_HOME/build-tools" >&2; exit 1; }
APK_CODE="$("$AAPT2" dump badging "$OUT/$NAME-release.apk" | sed -n "s/.*versionCode='\([0-9]*\)'.*/\1/p" | head -1)"
[ "$APK_CODE" = "$VERSION_CODE" ] || { echo "the APK's versionCode $APK_CODE is not $VERSION_CODE, VERSION's code" >&2; exit 1; }
APK_SHA="$(sha256sum "$OUT/$NAME-release.apk" | cut -d' ' -f1)"
# package_name and cert_sha256 are also what the gateway vouches for in /.well-known/assetlinks.json
# and what its browser sign-in hands back to (app_page.py), so a build with its own package ID needs no setting.
PACKAGE_NAME="$(head -1 "$ROOT/app/application-id.txt" | tr -d '[:space:]')"
printf '{"version_name": "%s", "version_code": %s, "sha256": "%s", "cert_sha256": "%s", "package_name": "%s", "size": %s, "min_sdk": 29, "target_sdk": 36, "flavor": "%s"}\n' \
  "$VERSION_NAME" "$VERSION_CODE" "$APK_SHA" "$CERT_SHA" "$PACKAGE_NAME" "$(stat -c %s "$OUT/$NAME-release.apk")" "$FLAVOR" > "$OUT/$NAME.json"
log "App bundle: $OUT/$NAME-release.aab"

log "Certificate fingerprint (the gateway publishes it in /.well-known/assetlinks.json)"
SIGN_STORE_PASS="$RELEASE_STORE_PASS" keytool -list -v -keystore "$RELEASE_KEYSTORE" -storepass:env SIGN_STORE_PASS -alias "$RELEASE_KEY_ALIAS" 2>/dev/null | grep -E 'SHA256:' || true
