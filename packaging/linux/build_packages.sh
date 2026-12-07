#!/usr/bin/env bash
# Turn the PyInstaller binary into an AppImage and a .deb, each with a menu entry and icon.
#
#   packaging/linux/build_packages.sh VERSION BINARY OUT_DIR
#
# VERSION may start with "v" (a tag). Needs dpkg-deb, and APPIMAGETOOL / APPIMAGE_RUNTIME pointing at
# appimagetool and its runtime (the release workflow downloads pinned, checksum-checked copies).
set -euo pipefail

version="${1#v}"
binary="$2"
out="$3"
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$out"

# .deb: the app in /opt/outreach, `outreach` on the PATH, and the menu entry and icon.
deb="$work/deb"
install -Dm755 "$binary" "$deb/opt/outreach/outreach"
mkdir -p "$deb/usr/bin"
ln -s /opt/outreach/outreach "$deb/usr/bin/outreach"
install -Dm644 "$here/outreach.desktop" "$deb/usr/share/applications/outreach.desktop"
install -Dm644 "$here/outreach.png" "$deb/usr/share/icons/hicolor/256x256/apps/outreach.png"
size_kb=$(du -sk "$deb" | cut -f1)
mkdir -p "$deb/DEBIAN"
sed -e "s/@VERSION@/${version}/" -e "s/@SIZE@/${size_kb}/" "$here/control" > "$deb/DEBIAN/control"
dpkg-deb --root-owner-group --build "$deb" "$out/outreach_${version}_amd64.deb"

# AppImage: one file that runs on most distributions.
appdir="$work/OutReach.AppDir"
install -Dm755 "$binary" "$appdir/usr/bin/outreach"
ln -s usr/bin/outreach "$appdir/AppRun"
install -Dm644 "$here/outreach.desktop" "$appdir/outreach.desktop"
install -Dm644 "$here/outreach.png" "$appdir/outreach.png"
install -Dm644 "$here/outreach.desktop" "$appdir/usr/share/applications/outreach.desktop"
install -Dm644 "$here/outreach.png" "$appdir/usr/share/icons/hicolor/256x256/apps/outreach.png"
ARCH=x86_64 VERSION="$version" APPIMAGE_EXTRACT_AND_RUN=1 \
  "${APPIMAGETOOL:?set APPIMAGETOOL to the appimagetool AppImage}" \
  --runtime-file "${APPIMAGE_RUNTIME:?set APPIMAGE_RUNTIME to the type2 runtime}" \
  "$appdir" "$out/OutReach-x86_64.AppImage"
