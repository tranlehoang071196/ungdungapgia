#pragma codepage 65001

#define MyAppName "Ứng dụng áp giá"
#define MyAppExeName "Ap_Gia_2026_HaTinh.exe"

#ifndef AppVersion
  #define AppVersionEnv GetEnv("APP_VERSION")
  #if AppVersionEnv == ""
    #define AppVersion "0.0.0"
  #else
    #define AppVersion AppVersionEnv
  #endif
#endif

#ifndef AppTag
  #define AppTagEnv GetEnv("PACKAGE_TAG")
  #if AppTagEnv == ""
    #define AppTag "manual"
  #else
    #define AppTag AppTagEnv
  #endif
#endif

[Setup]
AppId={{8C9E5A3D-4F2B-4A1E-9B7D-202646000001}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppPublisher=ApGia GPMB Ha Tinh
VersionInfoCompany=ApGia GPMB Ha Tinh
VersionInfoProductName={#MyAppName}
VersionInfoDescription=Trình cài đặt Ứng dụng Áp giá Bồi thường GPMB Hà Tĩnh 2026
DefaultDirName={localappdata}\Programs\ApGia
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
ChangesAssociations=yes
OutputDir=..\installer_output
OutputBaseFilename=Ap_Gia_2026_HaTinh_Setup_{#AppTag}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng trên màn hình nền"; GroupDescription: "Biểu tượng bổ sung:"; Flags: unchecked

[Files]
Source: "..\dist\Ap_Gia_2026_HaTinh\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\docs\HUONG_DAN_SU_DUNG.txt"; DestDir: "{app}"; Flags: ignoreversion

[Registry]
Root: HKCU; Subkey: "Software\Classes\.gpmb"; ValueType: string; ValueName: ""; ValueData: "ApGiaGPMB.Project"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\.apgia"; ValueType: string; ValueName: ""; ValueData: "ApGiaGPMB.Project"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\ApGiaGPMB.Project"; ValueType: string; ValueName: ""; ValueData: "Hồ sơ Áp giá Bồi thường GPMB"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\ApGiaGPMB.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"
Root: HKCU; Subkey: "Software\Classes\ApGiaGPMB.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Mở {#MyAppName}"; Flags: postinstall nowait skipifsilent
Filename: "{app}\{#MyAppExeName}"; Flags: nowait skipifnotsilent

[Code]
function IsWebView2Installed(): Boolean;
var
  pv: String;
begin
  Result :=
    (RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0')) or
    (RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0')) or
    (RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', pv) and (pv <> '') and (pv <> '0.0.0.0'));
end;

function InitializeSetup(): Boolean;
var
  ErrCode: Integer;
begin
  Result := True;
  if not IsWebView2Installed() then
  begin
    if MsgBox('Máy tính chưa cài Microsoft Edge WebView2 Runtime (bắt buộc cho giao diện ứng dụng trên Windows 10).' + #13#10 +
              'Bạn có muốn mở trang tải WebView2 chính thức của Microsoft ngay bây giờ không?', mbConfirmation, MB_YESNO) = IDYES then
    begin
      ShellExec('open', 'https://developer.microsoft.com/en-us/microsoft-edge/webview2/#download-section', '', '', SW_SHOWNORMAL, ewNoWait, ErrCode);
    end;
  end;
end;
