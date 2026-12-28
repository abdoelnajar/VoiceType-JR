; VoiceType â€” Smart Windows Setup Wizard (Inno Setup 6)
; Features:
;   - Standard Next -> Choose Folder -> Select Models -> Download -> Finish wizard
;   - SMART CHECK: detects if each selected model is ALREADY present in {app}\models\
;     and SKIPS downloading it automatically!
;   - Downloads missing models directly from GitHub Releases with progress + SHA-256 check
;   - Extracts automatically using Windows built-in tar.exe
;   - Desktop shortcut, Start Menu shortcut, optional silent Startup (--minimized)
;   - Official Windows Apps & Features uninstaller

#define MyAppName "VoiceType"
#define MyAppVersion "1.2.0"
#define MyAppPublisher "abdoelnajar"
#define ReleaseBaseUrl "https://github.com/abdoelnajar/VoiceType-JR/releases/download/models-v1"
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
LicenseFile=F:\VoiceType\LICENSE
OutputDir=F:\VoiceType\installer\output
OutputBaseFilename=VoiceType-Setup-v{#MyAppVersion}
SetupIconFile=F:\VoiceType\app\voicetype.ico
UninstallDisplayIcon={app}\app\voicetype.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Types]
Name: "recommended"; Description: "Recommended â€” Hybrid Engine (Both Egyptian Arabic + Turbo models)"
Name: "arabic_only"; Description: "Light â€” Egyptian Arabic model only (1.24 GB)"
Name: "custom"; Description: "Custom"; Flags: iscustom

[Components]
Name: "core"; Description: "VoiceType Application (Required)"; Types: recommended arabic_only custom; Flags: fixed
Name: "models"; Description: "Speech Models (skipped automatically if already installed)"
Name: "models\arabic"; Description: "Egyptian Arabic (arabic-ft-v3-int8, 1.24 GB)"; Types: recommended arabic_only
Name: "models\turbo"; Description: "Multilingual Turbo (large-v3-turbo, 1.39 GB â€” for Hybrid EN/AR)"; Types: recommended

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startupicon"; Description: "Start {#MyAppName} automatically with Windows (silently in tray)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "F:\VoiceType\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc"
Source: "F:\VoiceType\config.template.json"; DestDir: "{app}"; DestName: "config.json"; Flags: onlyifdoesntexist
Source: "F:\VoiceType\config.template.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "F:\VoiceType\requirements.lock.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "F:\VoiceType\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "F:\VoiceType\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "F:\VoiceType\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
Name: "{app}\models"
Name: "{app}\logs"
Name: "{app}\cache\hf"
Name: "{app}\cache\tmp"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\app\voicetype.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\voicetype.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\app\voicetype.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\voicetype.ico"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\app\voicetype.py"" --minimized"; WorkingDir: "{app}\app"; IconFilename: "{app}\app\voicetype.ico"; Tasks: startupicon

[Run]
Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: """{app}\app\voicetype.py"""; WorkingDir: "{app}\app"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[Code]
var
  DownloadPage: TDownloadWizardPage;
  NeedDlArabic: Boolean;
  NeedDlTurbo: Boolean;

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
    'Checking & downloading missing VoiceType speech modelsâ€¦',
    @OnDownloadProgress
  );
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  WantArabic, WantTurbo: Boolean;
  Msg: String;
begin
  Result := True;
  if CurPageID = wpReady then
  begin
    WantArabic := WizardIsComponentSelected('models\arabic');
    WantTurbo := WizardIsComponentSelected('models\turbo');

    NeedDlArabic := WantArabic and (not ModelAlreadyInstalled('arabic-ft-v3-ct2-int8'));
    NeedDlTurbo := WantTurbo and (not ModelAlreadyInstalled('large-v3-turbo'));

    if (not NeedDlArabic) and (not NeedDlTurbo) then
    begin
      if WantArabic or WantTurbo then
      begin
        Msg := 'Selected model(s) are already installed in this folder.' + #13#10 + 'Skipping download.';
        Log(Msg);
      end;
      Exit;
    end;

    DownloadPage.Clear;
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

procedure ExtractModelZip(const ZipName, TargetSubdir: String);
var
  ZipPath, DestDir: String;
  ResultCode: Integer;
begin
  ZipPath := ExpandConstant('{tmp}\') + ZipName;
  DestDir := ExpandConstant('{app}\models\') + TargetSubdir;
  if FileExists(ZipPath) then
  begin
    ForceDirectories(DestDir);
    WizardForm.StatusLabel.Caption := 'Extracting ' + TargetSubdir + 'â€¦';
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
    if NeedDlArabic then
      ExtractModelZip('arabic-ft-v3-ct2-int8.zip', 'arabic-ft-v3-ct2-int8');
    if NeedDlTurbo then
      ExtractModelZip('large-v3-turbo.zip', 'large-v3-turbo');
  end;
end;

