; VoiceType JR v1.3.0 — Zero-Prerequisite Windows 11 Setup Wizard (Inno Setup 6)
; Features:
;   - 100% Standalone: requires NO pre-installed Python or CUDA Toolkit!
;   - Unified Hybrid Engine (Egyptian Arabic + English Turbo)
;   - SMART CHECK: detects if runtime and/or models already exist in {app}
;     and SKIPS downloading them automatically!
;   - Downloads missing components directly inside the wizard with live % progress + SHA-256 check
;   - Extracts automatically using Windows built-in tar.exe
;   - Desktop shortcut, Start Menu shortcut, optional silent Startup (--minimized)
;   - Official Windows Apps & Features uninstaller

#define MyAppName "VoiceType JR"
#define MyAppVersion "1.3.0"
#define MyAppPublisher "abdoelnajar"
#define ReleaseBaseUrl "https://github.com/abdoelnajar/VoiceType-JR/releases/download/models-v1"
#define RuntimeSha256 "3ba678621e7776f08a6c62bd482fb5ad4072b6ea8fd9016a9f697e8ffb62d16f"
#define ArabicSha256 "698f60e2c9bea852aabd76d9305e161064b66ca8e6cadaca058fc255b8587a7f"
#define TurboSha256 "1359ff85f921cc37c7726106475b99fec6d6bb7c6825c50c21d351c073019b1e"

[Setup]
AppId={{8D6B9E34-4F91-4C8B-B6B2-6F9C83A1E412}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/abdoelnajar/VoiceType-JR
DefaultDirName=F:\VoiceType
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=output
OutputBaseFilename=VoiceType-Setup-v{#MyAppVersion}
SetupIconFile=..\app\voicetype.ico
UninstallDisplayIcon={app}\app\voicetype.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startupicon"; Description: "Start {#MyAppName} automatically with Windows (silently in system tray)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc"
Source: "..\config.template.json"; DestDir: "{app}"; DestName: "config.json"; Flags: onlyifdoesntexist
Source: "..\config.template.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.lock.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\SHA256SUMS.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
Name: "{app}\runtime"
Name: "{app}\models"
Name: "{app}\logs"
Name: "{app}\cache\hf"
Name: "{app}\cache\tmp"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\voicetype.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\voicetype.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\voicetype.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\voicetype.ico"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\voicetype.py"" --minimized"; WorkingDir: "{app}\app"; IconFilename: "{app}\app\voicetype.ico"; Tasks: startupicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\voicetype.py"""; WorkingDir: "{app}\app"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[Code]
var
  DownloadPage: TDownloadWizardPage;
  NeedDlRuntime: Boolean;
  NeedDlArabic: Boolean;
  NeedDlTurbo: Boolean;

function RuntimeAlreadyInstalled: Boolean;
begin
  Result :=
    FileExists(ExpandConstant('{app}\runtime\pythonw.exe')) and
    FileExists(ExpandConstant('{app}\runtime\Lib\site-packages\faster_whisper\__init__.py'));
end;

function ModelAlreadyInstalled(const Subdir: String): Boolean;
var
  ModelBin: String;
  Size64: Int64;
begin
  Result := False;
  ModelBin := ExpandConstant('{app}\models\') + Subdir + '\model.bin';
  if FileExists(ModelBin) and FileSize64(ModelBin, Size64) then
  begin
    { Any real Whisper model.bin is well over 100 MB }
    if Size64 > 104857600 then
      Result := True;
  end;
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  if Progress = ProgressMax then
    Log(Format('Downloaded %s (%d bytes)', [FileName, ProgressMax]));
  Result := True;
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(
    SetupMessage(msgWizardPreparing),
    'Downloading VoiceType JR portable GPU runtime & Hybrid speech models (SHA-256 verified)...',
    @OnDownloadProgress
  );
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpReady then
  begin
    NeedDlRuntime := not RuntimeAlreadyInstalled;
    NeedDlArabic := not ModelAlreadyInstalled('arabic-ft-v3-ct2-int8');
    NeedDlTurbo := not ModelAlreadyInstalled('large-v3-turbo');

    if (not NeedDlRuntime) and (not NeedDlArabic) and (not NeedDlTurbo) then
    begin
      Log('Runtime and both Hybrid models are already installed. Skipping download.');
      Exit;
    end;

    DownloadPage.Clear;
    if NeedDlRuntime then
      DownloadPage.Add('{#ReleaseBaseUrl}/runtime-win64-cu12.zip', 'runtime-win64-cu12.zip', '{#RuntimeSha256}');
    if NeedDlArabic then
      DownloadPage.Add('{#ReleaseBaseUrl}/arabic-ft-v3-ct2-int8.zip', 'arabic-ft-v3-ct2-int8.zip', '{#ArabicSha256}');
    if NeedDlTurbo then
      DownloadPage.Add('{#ReleaseBaseUrl}/large-v3-turbo.zip', 'large-v3-turbo.zip', '{#TurboSha256}');

    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
        Result := True;
      except
        if DownloadPage.AbortedByUser then
          Log('Download aborted by user.')
        else
          SuppressibleMsgBox(AddPeriod(GetExceptionMessage), mbCriticalError, MB_OK, IDOK);
        Result := False;
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;

procedure ExtractZipTo(const ZipName, DestDir, LabelText: String);
var
  ZipPath: String;
  ResultCode: Integer;
begin
  ZipPath := ExpandConstant('{tmp}\') + ZipName;
  if FileExists(ZipPath) then
  begin
    ForceDirectories(DestDir);
    WizardForm.StatusLabel.Caption := 'Extracting ' + LabelText + '...';
    Exec('tar.exe', Format('-xf "%s" -C "%s"', [ZipPath, DestDir]), '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    DeleteFile(ZipPath);
    if ResultCode <> 0 then
      MsgBox('Failed to extract ' + ZipName + ' (code ' + IntToStr(ResultCode) + ').', mbError, MB_OK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    if NeedDlRuntime then
      ExtractZipTo('runtime-win64-cu12.zip', ExpandConstant('{app}\runtime'), 'portable Python & CUDA runtime');
    if NeedDlArabic then
      ExtractZipTo('arabic-ft-v3-ct2-int8.zip', ExpandConstant('{app}\models\arabic-ft-v3-ct2-int8'), 'Egyptian Arabic model');
    if NeedDlTurbo then
      ExtractZipTo('large-v3-turbo.zip', ExpandConstant('{app}\models\large-v3-turbo'), 'English Turbo model');
  end;
end;
