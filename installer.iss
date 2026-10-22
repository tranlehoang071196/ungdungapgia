#pragma codepage 65001

#define MyAppName "Ứng dụng áp giá"
#define MyAppExeName "Ap_Gia_QD46_HaTinh.exe"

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
AppName={#MyAppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\ApGia
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=installer_output
OutputBaseFilename=Ứng dụng áp giá_{#AppTag}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng trên màn hình nền"; GroupDescription: "Biểu tượng bổ sung:"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "app\HUONG_DAN_SU_DUNG.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Mở {#MyAppName}"; Flags: postinstall nowait skipifsilent
