; Inno Setup script for MultyCapture
; Build:  iscc /DMyAppVersion=%VERSION% installer\windows\multycapture.iss
;   where  VERSION=$(sh installer/version.sh)
; Expects the PyInstaller one-folder bundle at dist\MultyCapture\ (repo root).

; No default. The preprocessor cannot read multycapture.__version__, so the
; only honest options are to be told the version or to refuse to build — and a
; literal here is exactly what let an installer label itself 0.1.0 while the
; application inside it reported something else.
#ifndef MyAppVersion
  #error Pass /DMyAppVersion=x.y.z — take the number from: sh installer/version.sh
#endif
#define MyAppName "MultyCapture"
#define MyAppPublisher "MultyCapture"
#define MyAppExeName "MultyCapture.exe"

[Setup]
AppId={{7F3B2C10-1E4D-4B7A-9E2F-9C1A2B3C4D5E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=Output
OutputBaseFilename=MultyCapture-Setup-{#MyAppVersion}
SetupIconFile=..\..\packaging\assets\multycapture.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Start {#MyAppName} automatically when Windows starts"; Flags: unchecked

[Files]
; Bundle the entire PyInstaller one-folder output.
Source: "..\..\dist\MultyCapture\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
; Optional run-at-startup: a shortcut in the common Startup folder (matches the
; admin install mode, unlike a per-user HKCU key).
Name: "{commonstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; \
  Flags: nowait postinstall skipifsilent

[Code]
// Setup closes a running MultyCapture by itself (CloseApplications); Uninstall
// does not, and left the files in use behind (seen 2026-12-12). So it asks the
// user to quit the program first. Only the copy in {app} counts, by its full
// path: OdooPLM, api and CoreBom install a MultyCapture.exe of their own, which
// AppMutex or a taskkill by name would take for this one.
function RunningCopies(Close: Boolean): Integer;
var
  Locator, Service, Found, Process: Variant;
  I: Integer;
begin
  Result := 0;
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Service := Locator.ConnectServer('.', 'root\cimv2');
    Found := Service.ExecQuery('SELECT * FROM Win32_Process WHERE Name = ''{#MyAppExeName}''');
    for I := 0 to Found.Count - 1 do begin
      Process := Found.ItemIndex(I);
      if not VarIsNull(Process.ExecutablePath) then
        if CompareText(Process.ExecutablePath, ExpandConstant('{app}\{#MyAppExeName}')) = 0 then begin
          Result := Result + 1;
          if Close then Process.Terminate(0);
        end;
    end;
  except
    Log('Cannot list the processes: ' + GetExceptionMessage);
  end;
end;

// Silent: nobody can answer, so the program is closed, as a silent Setup does.
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step <> usAppMutexCheck then Exit;
  if UninstallSilent then begin
    if RunningCopies(True) > 0 then Sleep(2000);
  end else
    while RunningCopies(False) > 0 do
      if MsgBox('{#MyAppName} is running.' + #13#10#13#10 +
                'Quit it from its icon next to the clock (right click, Quit), then press Retry.',
                mbError, MB_RETRYCANCEL) = IDCANCEL then Abort;
end;
