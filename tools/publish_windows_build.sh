#!/usr/bin/env bash
#
# Put the Windows build of tools/win-vm/check.sh --build on the build share,
# where the OmniaSolutions product installers take it:
#
#   bash tools/publish_windows_build.sh
#
#   <share>/Software/OmniaSolutions/MultyCapture/
#       MultyCapture-Setup-<version>.exe    the installer
#       multycapture/                       the frozen folder, the latest build: the
#                                           products install it as multycapture\
#                                           to record a problem report
#       multycapture.version                its version
#
# multycapture/ is replaced as a whole, so no file of an older build is left;
# the installers already there stay.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SHARE="${SHARE:-$HOME/workspace_virtual_machine/share}"
DEST="$SHARE/Software/OmniaSolutions/MultyCapture"
VERSION="$(sh "$REPO/installer/version.sh")"
SETUP="$REPO/dist-win/MultyCapture-Setup-$VERSION.exe"
FOLDER="$REPO/dist-win/multycapture"

die() { echo "error: $*" >&2; exit 1; }
[ -f "$SETUP" ] || die "$SETUP not found: run tools/win-vm/check.sh --build first."
[ -f "$FOLDER/MultyCapture.exe" ] || die "$FOLDER/MultyCapture.exe not found: run tools/win-vm/check.sh --build first."
[ -f "$FOLDER/LICENSE" ] || die "$FOLDER has no LICENSE: the folder is shipped by other installers and must carry the GPL."
# The folder must be the build of this version, not one left from before.
built="$(stat -c %Y "$FOLDER/MultyCapture.exe")"
setup="$(stat -c %Y "$SETUP")"
[ $(( setup - built )) -lt 3600 ] && [ $(( built - setup )) -lt 3600 ] \
    || die "$FOLDER and $SETUP were not built together (more than an hour apart)."

mkdir -p "$DEST"
cp "$SETUP" "$DEST/"
rm -rf "${DEST:?}/multycapture"
cp -a "$FOLDER" "$DEST/multycapture"
echo "$VERSION" > "$DEST/multycapture.version"
echo "Published MultyCapture $VERSION:"
echo "  $DEST/$(basename "$SETUP")"
echo "  $DEST/multycapture/MultyCapture.exe"
