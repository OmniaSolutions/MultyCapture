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
