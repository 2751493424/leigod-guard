; 雷神守护（LeigodGuard）安装包脚本 —— Inno Setup 6
;
; 为什么装到「当前用户的 LOCALAPPDATA」而不是 Program Files：
;   程序运行时会往 exe 同目录写 data\（配置、日志、令牌密文）。
;   Program Files 对普通账户只读，装在那里首次运行就写不了配置。
;   PrivilegesRequired=lowest 顺带避免了「装个小工具还要过 UAC」；
;   程序自己在需要时（点雷神界面）会单独申请管理员，与安装位置无关。
;
; 用法（由 tools/build_installer.py 调用，一般不手敲）：
;   ISCC.exe /DMyVersion=1.0.0 /DMySource=...\build\pack\LeigodGuard installer.iss

#ifndef MyVersion
  #define MyVersion "1.0.0"
#endif
#ifndef MySource
  #define MySource "..\build\pack\LeigodGuard"
#endif
#ifndef MyOutput
  #define MyOutput "..\build"
#endif
#ifndef MyIcon
  #define MyIcon "..\assets\icon.ico"
#endif

#define AppName "雷神守护"
#define AppNameEn "LeigodGuard"
#define AppPublisher "leigod-guard"
#define AppUrl "https://github.com/2751493424/leigod-guard"
#define RunKey "Software\Microsoft\Windows\CurrentVersion\Run"

[Setup]
AppId={{8E4C1F62-3B7A-4E2D-9C51-6A0D2F7B4E19}
AppName={#AppName}
AppVersion={#MyVersion}
AppVerName={#AppName} {#MyVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
VersionInfoVersion={#MyVersion}
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} 安装程序
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#MyVersion}

DefaultDirName={localappdata}\Programs\{#AppNameEn}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; 不提供「为所有用户安装」：那个分支需要 UAC，而且 Program Files 写不了 data\
PrivilegesRequiredOverridesAllowed=

ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes

WizardStyle=modern
WizardSizePercent=110
SetupIconFile={#MyIcon}
UninstallDisplayIcon={app}\{#AppNameEn}.exe
UninstallDisplayName={#AppName} {#MyVersion}
; 安装/卸载时如果程序正在跑，提示先关掉，避免覆盖正在使用的 dll
AppMutex=Global\LeigodGuard_SingleInstance
CloseApplications=no

OutputDir={#MyOutput}
OutputBaseFilename={#AppNameEn}-v{#MyVersion}-setup

[Languages]
Name: "chinese"; MessagesFile: "ChineseSimplified.isl"

[CustomMessages]
chinese.CreateDesktopIcon=创建桌面快捷方式
chinese.AutoStart=雷神启动时自动运行（推荐）
chinese.ExtraTasks=附加任务：
chinese.LaunchApp=立即运行 {#AppName}
chinese.Readme=使用说明

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:ExtraTasks}"; Flags: checkedonce
Name: "autostart"; Description: "{cm:AutoStart}"; GroupDescription: "{cm:ExtraTasks}"; Flags: unchecked

[Files]
Source: "{#MySource}\{#AppNameEn}.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MySource}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#MySource}\使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist isreadme
Source: "{#MySource}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppNameEn}.exe"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppNameEn}.exe"; Tasks: desktopicon

[Run]
; 装完默认直接启动。不带 --minimized：首次运行要让人看见界面去登录账号
Filename: "{app}\{#AppNameEn}.exe"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; 卸载前先杀掉程序与看门狗：exe 与 _internal 里的 dll 被占用会删不干净。
; 两者是同一个 exe，按映像名一次就够。
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppNameEn}.exe /F"; Flags: runhidden waituntilterminated; RunOnceId: "KillApp"
; 计划任务也要删，否则开机/雷神启动时还会去拉一个已不存在的 exe
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN ""LeigodGuard"" /F"; Flags: runhidden waituntilterminated; RunOnceId: "DelTaskMain"
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN ""LeigodWatch"" /F"; Flags: runhidden waituntilterminated; RunOnceId: "DelTaskWatch"

[UninstallDelete]
; data\ 里有账号令牌（加密后保存），默认保留，避免误删用户配置。
; 想彻底清理：卸载后手动删掉安装目录即可。

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    { 「雷神启动时自动运行本工具」= HKCU Run 项指向同一个 exe 的 --watcher 身份。
      程序自己的设置页写的是同一处，这里只是让用户装完就默认生效。 }
    if WizardIsTaskSelected('autostart') then
      RegWriteStringValue(HKCU, '{#RunKey}', 'LeigodGuardWatcher',
        '"' + ExpandConstant('{app}\{#AppNameEn}.exe') + '" --watcher');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    RegDeleteValue(HKCU, '{#RunKey}', 'LeigodGuardWatcher');
    RegDeleteValue(HKCU, '{#RunKey}', 'LeigodGuard');
  end;
end;
