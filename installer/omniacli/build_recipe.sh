#!/usr/bin/env bash
#
# MultyCapture for Linux, built by the OmniaCLI recipe "multycapture-deb"
# (README.md beside this file), in a Linux container machine whose image has
# the X11 and Qt libraries (OmniaCLI's build_images/debian11-gui).
# installer/debian/build_deb.sh stays as it is: this file freezes with Nuitka
# into dist/MultyCapture/, as build_deb.sh expects it, and calls it.
#
#   build_recipe.sh tests   the test suite under a virtual display,
#                           junit.xml in the output
#   build_recipe.sh build   the freeze, its self-test and the .deb in the output:
#                           multycapture_<version>_amd64.deb
#
# The version is the one OmniaCLI gives the build, written into
# src/multycapture/_version.py of the copy built, so the application and the
# package carry the same number.
#
# Everything comes from the environment the recipe sets:
#
#   MC_SOURCES           the exported MultyCapture        ({repo:MultyCapture})
#   MC_PYTHON            the recipe's Python 3.12         ({python})
#   MC_WORK              a folder of the build's own      ({work})
#   MC_OUT               where the results go             ({output})
#   OMNIA_BUILD_VERSION  the version (<year>.1.<n>)
#
set -euo pipefail

die() { echo "ERROR: $*" >&2; exit 1; }
say() { echo "=== $* ==="; }

WHAT="${1:-}"
[ "$WHAT" = tests ] || [ "$WHAT" = build ] || die "usage: build_recipe.sh tests|build"
for v in MC_SOURCES MC_PYTHON MC_WORK MC_OUT OMNIA_BUILD_VERSION; do
    [ -n "${!v:-}" ] || die "$v is not set: this file is run by the OmniaCLI recipe multycapture-deb"
done

SRC="$MC_WORK/multycapture"
say "the sources in $SRC"
rm -rf "$SRC"
mkdir -p "$MC_WORK"
cp -a "$MC_SOURCES" "$SRC"
find "$SRC" -name __pycache__ -prune -exec rm -rf {} +
rm -rf "$SRC/dist" "$SRC/build" "$SRC/installer/debian/pkgroot" "$SRC/installer/debian/out"

say "the version $OMNIA_BUILD_VERSION"
"$MC_PYTHON" "$SRC/installer/omniacli/stamp_version.py" "$SRC/src/multycapture/_version.py" "$OMNIA_BUILD_VERSION"
cd "$SRC"

# -noreset: Xvfb otherwise resets whenever its last client leaves, and a
# client connecting at that moment is refused (the reason is in the workflow,
# .github/workflows/build-installers.yml).
xvfb() { xvfb-run -a -s "-screen 0 1280x1024x24 -noreset" "$@"; }

if [ "$WHAT" = tests ]; then
    say "MultyCapture and its test packages"
    "$MC_PYTHON" -m pip install --disable-pip-version-check --quiet ".[test]"
    say "pytest"
    # the OCR tests skip themselves without tesseract: here they must run
    MULTYCAPTURE_REQUIRE_OCR=1 xvfb "$MC_PYTHON" -m pytest -p no:cacheprovider --junitxml="$MC_OUT/junit.xml"
    exit 0
fi

say "MultyCapture and Nuitka"
"$MC_PYTHON" -m pip install --disable-pip-version-check --quiet . "nuitka==4.0.8"

say "freezing with Nuitka"
# What packaging/multycapture.spec says to PyInstaller, said to Nuitka:
# pynput, mss and python-xlib load their X11 backend by name, at run time,
# and the AI client libraries, keyring and Qt's web engine stay out.
"$MC_PYTHON" -m nuitka \
    --mode=standalone \
    --assume-yes-for-downloads \
    --enable-plugin=pyside6 \
    --include-package=multycapture \
    --include-module=pynput.keyboard._xorg \
    --include-module=pynput.mouse._xorg \
    --include-module=mss.linux \
    --include-package=Xlib \
    --include-module=ewmh \
    --nofollow-import-to=tkinter \
    --nofollow-import-to=PySide6.QtWebEngineCore \
    --nofollow-import-to=PySide6.QtWebEngineWidgets \
    --nofollow-import-to=anthropic \
    --nofollow-import-to=openai \
    --nofollow-import-to=google.genai \
    --nofollow-import-to=keyring \
    --output-dir="$MC_WORK/nuitka" \
    --output-filename=MultyCapture \
    --report="$MC_WORK/nuitka/nuitka-report.xml" \
    --jobs="$(nproc)" \
    packaging/entry.py

[ -x "$MC_WORK/nuitka/entry.dist/MultyCapture" ] || die "Nuitka ended without $MC_WORK/nuitka/entry.dist/MultyCapture"
mkdir -p dist
mv "$MC_WORK/nuitka/entry.dist" dist/MultyCapture
# the GPL beside the executable, as the PyInstaller spec puts it
cp LICENSE dist/MultyCapture/LICENSE

say "the self-test of the frozen folder"
QT_QPA_PLATFORM=offscreen xvfb ./dist/MultyCapture/MultyCapture selftest

say "the package"
VERSION="$OMNIA_BUILD_VERSION" ARCH=amd64 bash installer/debian/build_deb.sh
cp "installer/debian/out/multycapture_${OMNIA_BUILD_VERSION}_amd64.deb" "$MC_OUT/"
echo "Result: $MC_OUT/multycapture_${OMNIA_BUILD_VERSION}_amd64.deb"
