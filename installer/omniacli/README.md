# MultyCapture from an OmniaCLI recipe

`tools/build_windows.sh` builds MultyCapture from the Linux host and stays as it
is. `build_recipe.bat` here makes the same freeze and the same installer as the
OmniaCLI recipe `multycapture`: the sources copied to the machine's disk, the
version OmniaCLI gives the build written into `src/multycapture/_version.py`
of that copy (`stamp_version.py`), the PyInstaller freeze and its `selftest`,
then the Inno Setup installer.

Two results go to the recipe's output:

- `MultyCapture-Setup-<version>.exe`, the installer;
- `MultyCapture-<version>.zip`, the frozen folder as `multycapture\`; a recipe
  that takes it as an input finds it unpacked in `{inputs}\<input>\multycapture`.

The recipe does not run the tests: some of them need a visible desktop, and a
recipe step runs without one. `tools/build_windows.sh` and the CI on `v*` tags
still run them.

## The recipe

```yaml
multycapture:
  label: MultyCapture (installer + frozen folder zip)
  build_on:
  - omnia-dev:OdooPLM-2.12-Compile
  first_number: 7
  repositories:
    MultyCapture:
      url: https://github.com/OmniaSolutions/MultyCapture.git
      branch: '2026'
      dev_branches:
      - matteo_dev_2026
  venv:
    python: C:\Users\uomnia\AppData\Local\Programs\Python\Python312\python.exe
  env:
    MC_SOURCES: '{sources}\MultyCapture'
    MC_PYTHON: '{python}'
    MC_WORK: C:\omniacli\work\multycapture
    MC_ISCC: C:\Users\uomnia\AppData\Local\Programs\InnoSetup673\ISCC.exe
    MC_OUT: '{output}'
  steps:
  - label: build_recipe.bat
    script: C:\Windows\System32\cmd.exe
    args:
    - /c
    - '{sources}\MultyCapture\installer\omniacli\build_recipe.bat'
    timeout: 3600
  results: MultyCapture-*
  publish: <share>/Software/OmniaSolutions/MultyCapture
  product: MultyCapture
```

`first_number: 7` because the versions up to 2026.1.6 were built before the
recipe.

## Linux: the recipe multycapture-deb

`build_recipe.sh` makes the Debian package in the OmniaCLI recipe
`multycapture-deb`, on a Linux container machine whose image has the X11 and
Qt libraries, a virtual display and tesseract (OmniaCLI's
`build_images/debian11-gui`). Debian 11, so the package installs on Debian 11
and later.

- `build_recipe.sh tests`: the test suite under `xvfb-run`, with the OCR
  tests required (`MULTYCAPTURE_REQUIRE_OCR=1`), `junit.xml` to the output;
- `build_recipe.sh build`: the version written as above, the freeze with
  Nuitka into `dist/MultyCapture/` (the modules `packaging/multycapture.spec`
  names for PyInstaller, named to Nuitka), its `selftest` under `xvfb-run`,
  then `installer/debian/build_deb.sh`, which stays as it is:
  `multycapture_<version>_amd64.deb` to the output.

Both read `MC_SOURCES`, `MC_PYTHON`, `MC_WORK`, `MC_OUT` and
`OMNIA_BUILD_VERSION` from the recipe.
