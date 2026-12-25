; Windows installer (Inno Setup 6): packaging\build-windows.ps1 runs it with /DVersion=<version>.
; Installs the packaged app and the Windows Firewall rule that blocks its internet access (the app refuses to start
; without it: netguard.py); removing the app removes the rule, and the hosts file line that blocks MediaPipe's usage
; reports if the person added it from the app (remove-hosts-line.ps1, written by the build from googleblock.py).
#ifndef Version
  #define Version "0.0.0"
#endif
#define Rule "Unhindered: no internet"

[Setup]
AppId={{E731A639-8C94-48CE-B5DB-BC560E187BB8}
AppName=Unhindered
AppVersion={#Version}
#if Pos("b", Version) > 0
AppVerName=Unhindered {#Version} (beta)
#else
AppVerName=Unhindered {#Version}
#endif
AppPublisher=Unhindered
AppPublisherURL=https://unhindered.tech
AppSupportURL=https://github.com/unhindered-tech/unhindered
DefaultDirName={autopf}\Unhindered
DefaultGroupName=Unhindered
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
SetupIconFile=..\unhindered\icons\unhindered.ico
OutputDir=..\build
OutputBaseFilename=unhindered-windows-setup
Compression=lzma2/fast
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
UninstallDisplayIcon={app}\unhindered.exe

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\build\dist\unhindered\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\RELEASE-NOTES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
; an update: the old program files go first (files the new version no longer has, such as replaced voices, would
; stay otherwise); the settings and recordings are elsewhere (%APPDATA%, %LOCALAPPDATA%) and are not touched
Type: filesandordirs; Name: "{app}\_internal"

[Registry]
; "Start with the computer" (General page) adds this login entry for the person; removed with the program
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Unhindered"; Flags: uninsdeletevalue dontcreatekey

[Icons]
Name: "{group}\Unhindered"; Filename: "{app}\unhindered.exe"
Name: "{group}\Unhindered stop"; Filename: "{app}\unhindered.exe"; Parameters: "--stop"
Name: "{autodesktop}\Unhindered"; Filename: "{app}\unhindered.exe"; Tasks: desktopicon

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#Rule}"" program=""{app}\unhindered.exe"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""{#Rule}"" dir=out action=block enable=yes program=""{app}\unhindered.exe"""; Flags: runhidden; StatusMsg: "Blocking the app's internet access (privacy)..."
Filename: "{app}\unhindered.exe"; Description: "Start Unhindered"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#Rule}"" program=""{app}\unhindered.exe"""; Flags: runhidden; RunOnceId: "DeleteFirewallRule"
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\remove-hosts-line.ps1"""; Flags: runhidden; RunOnceId: "RemoveHostsLine"
