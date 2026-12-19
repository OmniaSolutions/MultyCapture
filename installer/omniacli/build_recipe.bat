@echo off
rem MultyCapture for Windows, built by the OmniaCLI recipe "multycapture"
rem (README.md beside this file). tools/build_windows.sh stays as it is, for the
rem builds that do not go through a recipe: this file makes the same freeze and
rem the same installer.
rem
rem Two results, both in the recipe's output:
rem   MultyCapture-Setup-<version>.exe   the installer
rem   MultyCapture-<version>.zip         the frozen folder as multycapture\, which
rem                                      the OmniaSolutions products ship: a recipe
rem                                      that takes it as an input finds it in
rem                                      {inputs}\<input>\multycapture
rem
rem The version is the one OmniaCLI gives the build, written into
rem src\multycapture\_version.py of the copy built, so the application, the
rem installer and the file names carry the same number.
rem
rem Everything comes from the environment the recipe sets:
rem
rem   MC_SOURCES           the exported MultyCapture        ({sources}\MultyCapture)
rem   MC_PYTHON            the recipe's Python 3.12         ({python})
rem   MC_WORK              a folder on the machine's own disk
rem   MC_ISCC              Inno Setup's ISCC.exe
rem   MC_OUT               where the results go             ({output})
rem   OMNIA_BUILD_VERSION  the version (<year>.1.<n>)
setlocal
for %%v in (MC_SOURCES MC_PYTHON MC_WORK MC_ISCC MC_OUT OMNIA_BUILD_VERSION) do (
    if not defined %%v (
        echo ERROR: %%v is not set: this file is run by the OmniaCLI recipe multycapture
        exit /b 1
    )
)
set "SRC=%MC_WORK%\src"
if not exist "%MC_ISCC%" (
    echo ERROR: no Inno Setup at %MC_ISCC%
    exit /b 1
)

echo === the sources on the local disk ===
if exist "%MC_WORK%" rmdir /s /q "%MC_WORK%"
mkdir "%MC_WORK%" || exit /b 1
robocopy "%MC_SOURCES%" "%SRC%" /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP
if errorlevel 8 (
    echo ERROR: could not copy the sources to %SRC%
    exit /b 1
)

echo === the version %OMNIA_BUILD_VERSION% ===
"%MC_PYTHON%" "%SRC%\installer\omniacli\stamp_version.py" "%SRC%\src\multycapture\_version.py" "%OMNIA_BUILD_VERSION%" || exit /b 1

echo === MultyCapture and PyInstaller in the recipe's Python ===
cd /d "%SRC%" || exit /b 1
"%MC_PYTHON%" -m pip install --disable-pip-version-check --quiet ".[build]" || exit /b 1

echo === freezing with PyInstaller ===
"%MC_PYTHON%" -m PyInstaller --noconfirm --log-level ERROR packaging\multycapture.spec || exit /b 1
dist\MultyCapture\MultyCapture.exe selftest || exit /b 1
if not exist dist\MultyCapture\LICENSE (
    echo ERROR: no LICENSE in the frozen folder
    exit /b 1
)

echo === the installer ===
"%MC_ISCC%" /Q /DMyAppVersion=%OMNIA_BUILD_VERSION% installer\windows\multycapture.iss || exit /b 1
copy /y "installer\windows\Output\MultyCapture-Setup-%OMNIA_BUILD_VERSION%.exe" "%MC_OUT%\" || exit /b 1

echo === the frozen folder, zipped ===
mkdir "%MC_WORK%\zip" || exit /b 1
move dist\MultyCapture "%MC_WORK%\zip\multycapture" >nul || exit /b 1
"%MC_PYTHON%" -c "import shutil, sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2])" ^
    "%MC_OUT%\MultyCapture-%OMNIA_BUILD_VERSION%" "%MC_WORK%\zip" || exit /b 1
echo Results: %MC_OUT%\MultyCapture-Setup-%OMNIA_BUILD_VERSION%.exe, %MC_OUT%\MultyCapture-%OMNIA_BUILD_VERSION%.zip
exit /b 0
