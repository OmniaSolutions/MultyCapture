#!/usr/bin/env bash
#
# Build MultyCapture for Windows from the Linux host, on the build VM
# "OdooPLM 2.12 Compile" (every OmniaSolutions Windows build of a Python 3
# program runs there, Matteo 2026-12-08):
#
#   bash tools/build_windows.sh [<commit or branch>]     default: HEAD
#
# The commit is exported with `git archive`, so uncommitted changes are not in
# the build. In the VM: a venv of its own (%USERPROFILE%\mc_build\venv, made
# once from Python 3.12, MultyCapture's [build,test] extras installed into it),
# the test suite (the OCR tests skip: no tesseract there; CI runs them), the
# PyInstaller freeze, its selftest, and the Inno Setup installer. The build
# runs detached in the guest and is followed through its log and status file on
# the share: a build held on a guestcontrol pipe blocks once the pipe fills.
#
# It runs in the desktop session of the user, as a scheduled task: the tests
# that read real windows (UI Automation) need a visible desktop, and the build
# VM does not log in by itself. When nobody is logged in, the script logs the
# user in with the VM's keyboard (the password of VBOX_PASSFILE). Seen on
# 2026-12-08: run through guestcontrol, with no one logged in, 6 element tests
# failed on "The desktop must be visible" and 6 QSettings tests read back
# nothing.
#
# The result, on the build share:
#   Software/OmniaSolutions/MultyCapture/
#       MultyCapture-Setup-<version>.exe     the installer
#       MultyCapture_<version>_<commit>/     the frozen folder of this build
#       multycapture/                        the latest frozen folder, replaced whole:
#                                            the OmniaSolutions products install it as
#                                            multycapture\ to record a problem report
#       multycapture.version                 its version and commit
# and the commit is tagged v<version> here (pushing the tag is the operator's).
# A VM this script started is shut down at the end.
#
# With a link token of OmniaCLI (~/.omniacli-build-token, or OMNIACLI_TOKEN /
# OMNIACLI_TOKEN_FILE) the VM is OmniaCLI's machine OMNIACLI_MACHINE
# (build-windows, its account uomnia): a first job starts it when it is off,
# the user is logged in on its desktop with its keyboard as before, and the
# build is a job that starts the scheduled task and waits inside the VM until
# the task ends, so OmniaCLI never sees the VM idle while it builds. OmniaCLI
# shuts the VM down when no command came for 10 minutes.

set -u

BUILD_VM="${BUILD_VM:-OdooPLM 2.12 Compile}"
VBOX_USER="${VBOX_USER:-uomnia}"
VBOX_PASSFILE="${VBOX_PASSFILE:-$HOME/.vbox_uomnia}"
SHARE="${SHARE:-$HOME/workspace_virtual_machine/share}"
GUEST_SHARE="${GUEST_SHARE:-\\\\VBoxSvr\\share}"   # not Z:, a mapping the desktop session may not have
GUEST_PYTHON="${GUEST_PYTHON:-%LOCALAPPDATA%\\Programs\\Python\\Python312\\python.exe}"
POLL_SECONDS="${POLL_SECONDS:-20}"
MAX_MINUTES="${MAX_MINUTES:-60}"

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPTS="$SHARE/_build/scripts"
LOGS="$SHARE/_build/logs"
EXPORT="$SHARE/_build/multycapture_export"
RESULT="$SHARE/_build/multycapture_result"
DEST="$SHARE/Software/OmniaSolutions/MultyCapture"

die() { echo "ERROR: $*" >&2; exit 1; }

REF="${1:-HEAD}"
COMMIT="$(git -C "$REPO" rev-parse --verify "$REF^{commit}" 2>/dev/null)" \
    || die "$REF is not a commit of $REPO."
SHORT="${COMMIT:0:8}"
VERSION="$(git -C "$REPO" show "$COMMIT:src/multycapture/_version.py" \
    | sed -n 's/^VERSION = "\([^"]*\)"$/\1/p')"
[ -n "$VERSION" ] || die "No VERSION in src/multycapture/_version.py at $SHORT."
SETUP_NAME="MultyCapture-Setup-$VERSION.exe"
# Two installers never carry the same version.
[ ! -e "$DEST/$SETUP_NAME" ] || die "$DEST/$SETUP_NAME is already there: raise the version first."
TAG="v$VERSION"
if git -C "$REPO" rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    [ "$(git -C "$REPO" rev-parse "$TAG^{commit}")" = "$COMMIT" ] \
        || die "The tag $TAG is on another commit: raise the version first."
fi

command -v VBoxManage >/dev/null 2>&1 || die "VBoxManage not found."
[ -f "$VBOX_PASSFILE" ] || die "No password file for $VBOX_USER at $VBOX_PASSFILE."
OMNIACLI_MACHINE="${OMNIACLI_MACHINE:-build-windows}"
through_omniacli() { [ -n "${OMNIACLI_TOKEN:-}${OMNIACLI_TOKEN_FILE:-}" ] || [ -f "$HOME/.omniacli-build-token" ]; }
STARTED=""
if through_omniacli; then
    # a job, not `omniacli machine action start`: a start asked by hand keeps
    # the VM running for good, a job's start shuts it down when it is idle
    echo "== $BUILD_VM through OmniaCLI's machine $OMNIACLI_MACHINE"
    omniacli machine script --timeout 600 --label "MultyCapture: the VM up" --wait "$OMNIACLI_MACHINE" \
        'C:\Windows\System32\cmd.exe' /c ver || die "OmniaCLI could not start $OMNIACLI_MACHINE (above)."
elif ! VBoxManage list runningvms | grep -q "\"$BUILD_VM\""; then
    echo "== starting $BUILD_VM"
    VBoxManage startvm "$BUILD_VM" --type headless >/dev/null || die "Could not start $BUILD_VM."
    STARTED=1
    ready=""
    for _ in $(seq 1 60); do
        if VBoxManage guestcontrol "$BUILD_VM" run --username "$VBOX_USER" --passwordfile "$VBOX_PASSFILE" \
               --exe 'C:\Windows\System32\cmd.exe' -- cmd.exe /c ver >/dev/null 2>&1; then
            ready=1; break
        fi
        sleep 5
    done
    [ -n "$ready" ] || die "$BUILD_VM did not answer within 5 minutes."
fi
stop_vm() {
    [ -n "$STARTED" ] || return 0
    echo "== shutting $BUILD_VM down (this script started it)"
    VBoxManage guestcontrol "$BUILD_VM" run --username "$VBOX_USER" --passwordfile "$VBOX_PASSFILE" \
        --exe 'C:\Windows\System32\cmd.exe' -- cmd.exe /c 'shutdown /s /f /t 0' >/dev/null 2>&1
}
trap stop_vm EXIT

guest() {
    VBoxManage guestcontrol "$BUILD_VM" run --username "$VBOX_USER" --passwordfile "$VBOX_PASSFILE" \
        --exe 'C:\Windows\System32\cmd.exe' -- cmd.exe /c "$@" 2>&1 | tr -d '\r'
}
console_user() { guest 'query user' | grep -i " console "; }
if [ -z "$(console_user)" ]; then
    echo "== logging $VBOX_USER in on the VM's desktop"
    VBoxManage controlvm "$BUILD_VM" keyboardputscancode 1c 9c    # Enter: away from the lock screen
    sleep 3
    VBoxManage controlvm "$BUILD_VM" keyboardputstring "$(tr -d '\n' < "$VBOX_PASSFILE")"
    VBoxManage controlvm "$BUILD_VM" keyboardputscancode 1c 9c
    for _ in $(seq 1 24); do [ -n "$(console_user)" ] && break; sleep 5; done
    [ -n "$(console_user)" ] || die "$VBOX_USER is not logged in on the desktop of $BUILD_VM."
    sleep 20    # the desktop and the shares of the session
fi

echo "MultyCapture $(git -C "$REPO" branch --show-current) at $REF = $SHORT, version $VERSION"
[ -z "$(git -C "$REPO" status --porcelain --untracked-files=no)" ] \
    || echo "Note: $REPO has uncommitted changes; they are not in the build."

echo "== exporting $SHORT to the share"
rm -rf "$EXPORT" "$RESULT" && mkdir -p "$EXPORT" "$RESULT" "$SCRIPTS" "$LOGS" || die "Cannot prepare the share."
git -C "$REPO" archive "$COMMIT" | tar -x -C "$EXPORT" || die "git archive failed."

G="$GUEST_SHARE"
line() { printf '%s\n' "$1"; }
{
    line '@echo off'
    line "call :body > $G\\_build\\logs\\multycapture.log 2>&1"
    line 'set "STEP_EXIT=%errorlevel%"'
    line "> $G\\_build\\logs\\multycapture.status echo EXIT %STEP_EXIT%"
    line 'exit /b %STEP_EXIT%'
    line ':body'
    line 'setlocal'
    line 'set WORK=%USERPROFILE%\mc_build'
    line 'if not defined INNO_ROOT set INNO_ROOT=%LOCALAPPDATA%\Programs\InnoSetup673'
    line 'if not exist "%INNO_ROOT%\ISCC.exe" (echo ERROR: no Inno Setup in %INNO_ROOT% & exit /b 1)'
    line 'echo === copying the sources to the VM ==='
    line "robocopy $G\\_build\\multycapture_export \"%WORK%\\src\" /MIR /NFL /NDL /NJH /NJS /NP >nul"
    line 'if errorlevel 8 exit /b 1'
    line 'echo === preparing the venv ==='
    line "if not exist \"%WORK%\\venv\\Scripts\\python.exe\" \"$GUEST_PYTHON\" -m venv \"%WORK%\\venv\""
    line 'if not exist "%WORK%\venv\Scripts\python.exe" (echo ERROR: no venv & exit /b 1)'
    line 'set PY=%WORK%\venv\Scripts\python.exe'
    line 'cd /d "%WORK%\src"'
    line '"%PY%" -m pip install --quiet --upgrade pip'
    line '"%PY%" -m pip install --quiet ".[build,test]"'
    line 'if errorlevel 1 exit /b 1'
    line 'echo === running the tests ==='
    # the installed package, not the sources: what is frozen is what is tested
    line '"%PY%" -m pytest -q -p no:cacheprovider'
    line 'if errorlevel 1 exit /b 1'
    line 'echo === freezing with PyInstaller ==='
    line 'if exist dist rmdir /s /q dist'
    line '"%PY%" -m PyInstaller --noconfirm --log-level ERROR packaging\multycapture.spec'
    line 'if errorlevel 1 exit /b 1'
    line 'dist\MultyCapture\MultyCapture.exe selftest'
    line 'if errorlevel 1 exit /b 1'
    line 'if not exist dist\MultyCapture\LICENSE (echo ERROR: no LICENSE in the frozen folder & exit /b 1)'
    line 'echo === building the installer ==='
    line "\"%INNO_ROOT%\\ISCC.exe\" /Q /DMyAppVersion=$VERSION installer\\windows\\multycapture.iss"
    line 'if errorlevel 1 exit /b 1'
    line 'echo === copying the build to the share ==='
    line "robocopy dist\\MultyCapture $G\\_build\\multycapture_result\\multycapture /MIR /NFL /NDL /NJH /NJS /NP >nul"
    line 'if errorlevel 8 exit /b 1'
    line "copy /y installer\\windows\\Output\\$SETUP_NAME $G\\_build\\multycapture_result\\ >nul"
    line 'if errorlevel 1 exit /b 1'
    line 'exit /b 0'
} | sed 's/$/\r/' > "$SCRIPTS/multycapture.bat"
rm -f "$LOGS/multycapture.status" "$LOGS/multycapture.log"

echo "== building in $BUILD_VM, in the desktop session"
# A start date in the past: the task never starts by itself, /Run starts it.
guest "schtasks /Create /F /TN mc_build /SC ONCE /SD 01/01/2020 /ST 00:00 /IT /RU $VBOX_USER /TR \\\\VBoxSvr\\share\\_build\\scripts\\multycapture.bat" \
    | grep -q SUCCESS || die "Could not create the build task in $BUILD_VM."
# The VM reports a battery (VirtualBox passes the host's power state), and
# schtasks makes tasks that do not start on batteries: the task stays "Queued"
# and nothing runs (seen 2026-12-08). Allowed for this task only.
printf '%s\r\n' 'param([string]$Name)' \
    '$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries' \
    'Set-ScheduledTask -TaskName $Name -Settings $settings | Out-Null' > "$SCRIPTS/allow_on_battery.ps1"
guest "powershell.exe -NoProfile -ExecutionPolicy Bypass -File $G\\_build\\scripts\\allow_on_battery.ps1 -Name mc_build" \
    | grep -q . && die "Could not let the build task start on batteries in $BUILD_VM."
if through_omniacli; then
    # the job starts the task and waits for its status file, inside the VM
    printf '%s\r\n' '@echo off' \
        'schtasks /Run /TN mc_build >nul || (echo Could not start the build task & exit /b 1)' \
        'schtasks /Delete /F /TN mc_build >nul' \
        'echo the build runs in the desktop session' \
        'set /a n=0' \
        ':wait' \
        "if exist $G\\_build\\logs\\multycapture.status goto done" \
        'set /a n+=1' \
        "if %n% geq $((MAX_MINUTES * 4)) (echo still running after $MAX_MINUTES minutes & exit /b 1)" \
        'ping -n 16 127.0.0.1 >nul' \
        'goto wait' \
        ':done' \
        "for /f \"tokens=2\" %%e in ($G\\_build\\logs\\multycapture.status) do exit /b %%e" \
        'exit /b 1' > "$SCRIPTS/multycapture_wait.bat"
    code=0
    omniacli machine script --timeout $((MAX_MINUTES * 60 + 300)) --label "MultyCapture $VERSION" --wait \
        "$OMNIACLI_MACHINE" 'C:\Windows\System32\cmd.exe' /c "$G\\_build\\scripts\\multycapture_wait.bat" || code=$?
    [ "$code" != 2 ] || die "OmniaCLI did not run the build on $OMNIACLI_MACHINE (above)."
    [ -f "$LOGS/multycapture.status" ] || die "The build did not finish. The log is $LOGS/multycapture.log."
else
    guest 'schtasks /Run /TN mc_build' | grep -q SUCCESS || die "Could not start the build task in $BUILD_VM."
    guest 'schtasks /Delete /F /TN mc_build' >/dev/null
fi

deadline=$(( $(date +%s) + MAX_MINUTES * 60 ))
shown=""
while [ ! -f "$LOGS/multycapture.status" ]; do
    [ "$(date +%s)" -lt "$deadline" ] || die "Still running after $MAX_MINUTES minutes. The log is $LOGS/multycapture.log."
    sleep "$POLL_SECONDS"
    current="$(tr -d '\r' < "$LOGS/multycapture.log" 2>/dev/null | grep '^=== ' | tail -1)"
    if [ -n "$current" ] && [ "$current" != "$shown" ]; then
        echo "  $(date +%H:%M) ${current//=== /}"
        shown="$current"
    fi
done
status="$(sed -n 's/^EXIT //p' "$LOGS/multycapture.status" | tr -d '\r ')"
if [ "$status" != 0 ]; then
    tr -d '\r' < "$LOGS/multycapture.log" | tail -n 30
    die "The build failed (exit ${status:-?}). Full log: $LOGS/multycapture.log"
fi
[ -f "$RESULT/$SETUP_NAME" ] || die "The build ended without $SETUP_NAME."
[ -f "$RESULT/multycapture/MultyCapture.exe" ] || die "The build ended without the frozen folder."

echo "== publishing to $DEST"
mkdir -p "$DEST" || die "Cannot create $DEST."
cp "$RESULT/$SETUP_NAME" "$DEST/" \
    && cp -a "$RESULT/multycapture" "$DEST/MultyCapture_${VERSION}_$SHORT" \
    && cp "$LOGS/multycapture.log" "$DEST/MultyCapture_${VERSION}_$SHORT/build.log" \
    && rm -rf "${DEST:?}/multycapture" \
    && cp -a "$RESULT/multycapture" "$DEST/multycapture" \
    && printf '%s %s\n' "$VERSION" "$COMMIT" > "$DEST/multycapture.version" \
    || die "Cannot copy the build to $DEST."
rm -rf "$EXPORT" "$RESULT"
git -C "$REPO" tag "$TAG" "$COMMIT" 2>/dev/null || true

echo
echo "Built MultyCapture $VERSION from $SHORT (tag $TAG, local):"
echo "  $DEST/$SETUP_NAME"
echo "  $DEST/multycapture/MultyCapture.exe (the latest, read by the products)"
