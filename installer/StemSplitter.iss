; Stem Splitter installer (Inno Setup 6.4, per-user, no admin).
;
; Build with installer\build.ps1, which stages uv.exe, generates build\manifest.inc from
; installer\downloads.json (the model/ffmpeg download list) and runs ISCC with /DAppVersion=...
;
; Installed layout, see docs/plan/windows-installer.md:
;   {app}\app          stemsplit.py, stemsplit_gui.py, stemsplit.ico
;   {app}\tools        uv.exe + its licences
;   {app}\python       uv-managed CPython (UV_PYTHON_INSTALL_DIR)
;   {app}\env          virtual environment with the pinned packages
;   {app}\ffmpeg\bin   LGPL ffmpeg build
;   %LOCALAPPDATA%\StemSplitter   settings.json, default model folder, work, logs
; Silent-install options: /DIR= (Inno), /MODELDIR= /OUTDIR= (ours), /DELETEMODELS on the uninstaller.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#define AppName "Stem Splitter"

[Setup]
AppId={{7E2B5C1A-3D4F-4A86-9B0E-5C6D1F2A8E47}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Stem Splitter contributors
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableReadyPage=no
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
WizardImageFile=assets\wizard-large-164x314.bmp,assets\wizard-large-192x386.bmp,assets\wizard-large-246x459.bmp,assets\wizard-large-273x556.bmp,assets\wizard-large-328x604.bmp,assets\wizard-large-355x700.bmp,assets\wizard-large-410x797.bmp
WizardSmallImageFile=assets\wizard-small-55x55.bmp,assets\wizard-small-64x68.bmp,assets\wizard-small-83x80.bmp,assets\wizard-small-92x97.bmp,assets\wizard-small-110x106.bmp,assets\wizard-small-119x123.bmp,assets\wizard-small-138x140.bmp
SetupIconFile=assets\stemsplit.ico
UninstallDisplayIcon={app}\app\stemsplit.ico
UninstallDisplayName={#AppName}
LicenseFile=..\LICENSE
OutputDir=..\dist
#ifdef DevBuild
OutputBaseFilename=StemSplitter-Setup-{#AppVersion}-dev
#else
OutputBaseFilename=StemSplitter-Setup-{#AppVersion}
#endif
Compression=lzma2/max
SolidCompression=yes
ShowLanguageDialog=no
UsePreviousAppDir=yes
CloseApplications=no
; Always write %TEMP%\Setup Log <date> #NNN.txt: error messages point there for uv's output.
SetupLogging=yes
; Setup keeps its own progress pages for the long steps; the final page shows the smoke-test result.
DisableFinishedPage=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nStem Splitter splits songs into studio stems: vocals, drums, bass, guitar, keys and more, with a REAPER project for each song.%n%nSetup downloads about 11 GB from the original sources (Python packages, separation models and ffmpeg), so it needs an internet connection and can take a while. It installs for your user account only and does not need administrator rights.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\app\stemsplit.py"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\app\stemsplit_gui.py"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\app\stemsplit.ico"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\requirements\windows-cuda.txt"; DestDir: "{app}\requirements"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD-PARTY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\MODELS.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build\stage\uv.exe"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "..\build\stage\licenses\*"; DestDir: "{app}\tools\licenses"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\env\Scripts\pythonw.exe"; Parameters: """{app}\app\stemsplit_gui.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\stemsplit.ico"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\env\Scripts\pythonw.exe"; Parameters: """{app}\app\stemsplit_gui.py"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\stemsplit.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\env\Scripts\pythonw.exe"; Parameters: """{app}\app\stemsplit_gui.py"""; WorkingDir: "{app}\app"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent; Check: SetupSucceeded

; Only folders Setup itself creates inside {app}. {app} itself is removed by Inno only if it ends up empty, and the
; output folder and the model folder are never listed here (see CurUninstallStepChanged for the models).
[UninstallDelete]
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\env"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\ffmpeg"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\requirements"
Type: filesandordirs; Name: "{app}\_uvcache"
Type: files; Name: "{app}\installed-models.txt"

[Code]
#include "..\build\manifest.inc"

const
  MB = 1048576;
  GB = 1073741824;
  // CUDA 12.8 wheels need NVIDIA driver 570.65 or newer on Windows.
  MinDriverMajor = 570;
  MinDriverMinor = 65;

// Rough free-space needs, per drive (the manifest gives the exact model bytes).
function NeedAppBytes: Int64;   // env (~8 GB), Python, ffmpeg, plus uv's package cache until it is deleted
begin
  Result := Int64(12) * GB;
end;

function NeedTempBytes: Int64;  // one model file at a time (largest ~1.7 GB) plus the ffmpeg zip
begin
  Result := Int64(2300) * MB;
end;

var
  InfoPage: TOutputMsgMemoWizardPage;
  ModelDirPage, OutDirPage: TInputDirWizardPage;
  CheckPage: TWizardPage;
  GpuTitle, GpuText, DiskTitle, DiskText: TNewStaticText;
  DownloadPage: TDownloadWizardPage;
  PackagePage: TOutputMarqueeProgressWizardPage;
  GpuName, GpuDriver: String;
  GpuReady: Boolean;
  InstallError, SmokeResult: String;
  OverallBase, OverallTotal: Int64;   // bytes, for the all-models progress bar (0 total = per-file bar only)
  OverallLabel: String;
  DiskOk: Boolean;
  UvLine: String;

// ---------- small helpers ----------

function GetParam(const Name: String): String;
var
  I: Integer;
  Prefix, P: String;
begin
  Result := '';
  Prefix := '/' + Uppercase(Name) + '=';
  for I := 1 to ParamCount do begin
    P := ParamStr(I);
    if Pos(Prefix, Uppercase(P)) = 1 then begin
      Result := RemoveQuotes(Copy(P, Length(Prefix) + 1, MaxInt));
      Exit;
    end;
  end;
end;

// True if a bare switch such as /DELETEMODELS was passed (with or without "=value").
function HasSwitch(const Name: String): Boolean;
var
  I: Integer;
  P: String;
begin
  Result := False;
  for I := 1 to ParamCount do begin
    P := Uppercase(ParamStr(I));
    if (P = '/' + Uppercase(Name)) or (Pos('/' + Uppercase(Name) + '=', P) = 1) then begin
      Result := True;
      Exit;
    end;
  end;
end;

function FormatBytes(const B: Int64): String;
var
  T: Int64;
begin
  if B >= GB then begin
    T := (B * 10 + GB div 2) div GB;
    Result := IntToStr(T div 10) + '.' + IntToStr(T mod 10) + ' GB';
  end else
    Result := IntToStr((B + MB - 1) div MB) + ' MB';
end;

function HexDigit(V: Integer): String;
begin
  if V < 10 then
    Result := Chr(48 + V)
  else
    Result := Chr(87 + V);
end;

function Hex4(V: Integer): String;
begin
  Result := HexDigit((V div 4096) mod 16) + HexDigit((V div 256) mod 16) + HexDigit((V div 16) mod 16) + HexDigit(V mod 16);
end;

// JSON string literal; non-ASCII characters are written as \uXXXX because the file is read as UTF-8 by Python.
function JsonStr(const S: String): String;
var
  I, C: Integer;
begin
  Result := '"';
  for I := 1 to Length(S) do begin
    C := Ord(S[I]);
    if S[I] = '\' then
      Result := Result + '\\'
    else if S[I] = '"' then
      Result := Result + '\"'
    else if (C < 32) or (C > 126) then
      Result := Result + '\u' + Hex4(C)
    else
      Result := Result + S[I];
  end;
  Result := Result + '"';
end;

// Reads one string value from a flat JSON file; '' if absent, not a string, or it contains \u escapes.
function JsonRead(const FileName, Key: String): String;
var
  Raw: AnsiString;
  S, Between: String;
  P, I: Integer;
begin
  Result := '';
  if not LoadStringFromFile(FileName, Raw) then Exit;
  S := String(Raw);
  P := Pos('"' + Key + '"', S);
  if P = 0 then Exit;
  S := Copy(S, P + Length(Key) + 2, MaxInt);
  P := Pos('"', S);
  if P = 0 then Exit;
  Between := Copy(S, 1, P - 1);
  if (Pos(',', Between) > 0) or (Pos('}', Between) > 0) then Exit;  // value is not a string
  S := Copy(S, P + 1, MaxInt);
  I := 1;
  while I <= Length(S) do begin
    if S[I] = '"' then Exit;
    if S[I] = '\' then begin
      if (I < Length(S)) and (S[I + 1] = 'u') then begin Result := ''; Exit; end;
      I := I + 1;
    end;
    Result := Result + S[I];
    I := I + 1;
  end;
  Result := '';
end;

function DataRoot: String;
begin
  Result := ExpandConstant('{localappdata}\StemSplitter');
end;

function SettingsFile: String;
begin
  Result := DataRoot + '\settings.json';
end;

function InstalledListFile: String;
begin
  Result := ExpandConstant('{app}\installed-models.txt');
end;

function SetupSucceeded: Boolean;
begin
  Result := InstallError = '';
end;

function DriveRoot(const Path: String): String;
begin
  Result := Uppercase(ExtractFileDrive(ExpandFileName(Path))) + '\';
end;

function FreeOn(const Path: String): Int64;
var
  Free, Total: Int64;
begin
  if GetSpaceOnDisk64(DriveRoot(Path), Free, Total) then
    Result := Free
  else
    Result := -1;  // unknown: do not block
end;

// ---------- model files ----------

function ModelPresent(const Dir: String; I: Integer): Boolean;
var
  Size: Int64;
begin
  Result := False;
  if FileSize64(AddBackslash(Dir) + MFile[I], Size) then begin
    if MMutable[I] then
      Result := Size > 0          // tracks a branch upstream: any non-empty copy will do
    else
      Result := Size = MSize[I];  // a file with the wrong size is a partial download: fetch it again
  end;
end;

function MissingModelBytes(const Dir: String): Int64;
var
  I: Integer;
begin
  Result := 0;
  for I := 0 to ManifestCount - 1 do
    if not ModelPresent(Dir, I) then
      Result := Result + MSize[I];
end;

function MissingModelCount(const Dir: String): Integer;
var
  I: Integer;
begin
  Result := 0;
  for I := 0 to ManifestCount - 1 do
    if not ModelPresent(Dir, I) then
      Result := Result + 1;
end;

// Records a file Setup itself put in the model folder, so the uninstaller can remove exactly those files.
procedure RecordInstalledModel(const FullPath: String);
var
  L: TStringList;
begin
  L := TStringList.Create;
  try
    if FileExists(InstalledListFile) then L.LoadFromFile(InstalledListFile);
    if L.IndexOf(FullPath) < 0 then begin
      L.Add(FullPath);
      L.SaveToFile(InstalledListFile);
    end;
  finally
    L.Free;
  end;
end;

function InManifest(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 0 to ManifestCount - 1 do
    if CompareText(MFile[I], Name) = 0 then begin
      Result := True;
      Exit;
    end;
end;

// ---------- GPU and disk checks ----------

procedure NvidiaLog(const S: String; const Error, FirstLine: Boolean);
var
  P: Integer;
  Line: String;
begin
  Line := Trim(S);
  if Error or (Line = '') or (GpuName <> '') then Exit;
  P := Pos(',', Line);
  if P > 0 then begin
    GpuName := Trim(Copy(Line, 1, P - 1));
    GpuDriver := Trim(Copy(Line, P + 1, MaxInt));
  end;
end;

procedure DetectGpu;
var
  ResultCode, P, Major, Minor: Integer;
begin
  GpuName := '';
  GpuDriver := '';
  GpuReady := False;
  try
    ExecAndLogOutput(ExpandConstant('{cmd}'), '/C nvidia-smi --query-gpu=name,driver_version --format=csv,noheader',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode, @NvidiaLog);
  except
    Log('nvidia-smi: ' + GetExceptionMessage);
  end;
  if GpuName <> '' then begin
    P := Pos('.', GpuDriver);
    if P > 0 then begin
      Major := StrToIntDef(Copy(GpuDriver, 1, P - 1), 0);
      Minor := StrToIntDef(Copy(GpuDriver, P + 1, 2), 0);
      GpuReady := (Major > MinDriverMajor) or ((Major = MinDriverMajor) and (Minor >= MinDriverMinor));
    end;
  end;
  Log('GPU: "' + GpuName + '" driver "' + GpuDriver + '"');
end;

// Free space needed on `Drive` (e.g. 'C:\') by everything Setup will put there.
function NeedOnDrive(const Drive: String): Int64;
begin
  Result := 0;
  if DriveRoot(WizardDirValue) = Drive then Result := Result + NeedAppBytes;
  if DriveRoot(ModelDirPage.Values[0]) = Drive then Result := Result + MissingModelBytes(ModelDirPage.Values[0]);
  if DriveRoot(ExpandConstant('{tmp}')) = Drive then Result := Result + NeedTempBytes;
end;

function DiskLine(const What, Path: String; var Ok: Boolean): String;
var
  Drive: String;
  Need, Free: Int64;
begin
  Drive := DriveRoot(Path);
  Need := NeedOnDrive(Drive);
  Free := FreeOn(Path);
  Result := Format('%s (%s): needs about %s, %s free', [What, Drive, FormatBytes(Need), FormatBytes(Free)]);
  if (Free >= 0) and (Free < Need) then begin
    Ok := False;
    Result := Result + '  - not enough';
  end;
end;

procedure RefreshCheckPage;
var
  Ok: Boolean;
  T: String;
begin
  if GpuName = '' then begin
    GpuText.Caption := 'No NVIDIA graphics card was found. Stem Splitter will still work, but on the processor only, which is very slow: expect hours per song instead of minutes. You can continue anyway.';
    GpuText.Font.Color := $006AB2;
  end else if not GpuReady then begin
    GpuText.Caption := GpuName + ', driver ' + GpuDriver + '. This driver is older than ' + IntToStr(MinDriverMajor) + '.' + IntToStr(MinDriverMinor) +
      ', the version recommended for CUDA 12.8. The GPU may still work; if it does not, splitting runs on the processor and is very slow. ' +
      'The self-test at the end of Setup tells you which. Updating the NVIDIA driver avoids the problem.';
    GpuText.Font.Color := $006AB2;
  end else begin
    GpuText.Caption := GpuName + ', driver ' + GpuDriver + '. Ready for GPU splitting.';
    GpuText.Font.Color := $327D2E;
  end;

  Ok := True;
  T := DiskLine('Program and Python packages', WizardDirValue, Ok) + #13#10 +
       DiskLine('Models', ModelDirPage.Values[0], Ok) + #13#10 +
       DiskLine('Temporary downloads', ExpandConstant('{tmp}'), Ok);
  DiskOk := Ok;
  if Ok then
    DiskText.Font.Color := $327D2E
  else begin
    T := T + #13#10#13#10 + 'Free some space or choose another folder (use Back), then continue.';
    DiskText.Font.Color := $2828C6;
  end;
  DiskText.Caption := T;
end;

// ---------- wizard pages ----------

function ModelsSummary: String;
var
  I: Integer;
  Total: Int64;
begin
  Total := 0;
  for I := 0 to ManifestCount - 1 do Total := Total + MSize[I];
  Result := IntToStr(ManifestCount) + ' files, ' + FormatBytes(Total);
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  if OverallTotal > 0 then begin
    DownloadPage.SetProgress((OverallBase + Progress) div MB, OverallTotal div MB);
    DownloadPage.SetText(OverallLabel,
      FormatBytes(OverallBase + Progress) + ' of ' + FormatBytes(OverallTotal) + ' downloaded in total');
  end;
  Result := True;
end;

procedure InitializeWizard;
var
  Defaults: String;
begin
  LoadManifest;

  InfoPage := CreateOutputMsgMemoPage(wpLicense, 'What will be downloaded',
    'Setup fetches everything it needs from the original sources. Nothing below is bundled in this installer.',
    'Please read this list, then click Next.',
    'Python packages (about 3 GB download, about 8 GB installed)' + #13#10 +
    '  PyTorch with CUDA 12.8 from download.pytorch.org, audio-separator and its libraries from pypi.org. Installed with uv into a private environment.' + #13#10 + #13#10 +
    'Python 3.12 (about 30 MB)' + #13#10 +
    '  The python-build-standalone build, fetched by uv from github.com/astral-sh/python-build-standalone.' + #13#10 + #13#10 +
    'Separation models (' + ModelsSummary + ')' + #13#10 +
    '  From the audio-separator model release on github.com/nomadkaraoke/python-audio-separator. Each file is checked against a known SHA-256 checksum. Files already present in the model folder are skipped, so you can reuse an existing folder. MODELS.md lists every model, its author and its license.' + #13#10 + #13#10 +
    'ffmpeg (about 80 MB)' + #13#10 +
    '  An LGPL build from github.com/BtbN/FFmpeg-Builds. Setup checks that it is not a GPL build.' + #13#10 + #13#10 +
    'You need an internet connection until Setup finishes, and about 20 GB of free disk space in total while it runs. If it is interrupted, run it again: finished downloads are skipped.');

  ModelDirPage := CreateInputDirPage(wpSelectDir, 'Model folder',
    'Where should the separation models be stored?',
    'The models take about ' + ModelsSummary + '. Setup skips model files that are already in the folder, so you can point it at an existing folder.',
    False, 'New Folder');
  ModelDirPage.Add('Model folder:');

  OutDirPage := CreateInputDirPage(ModelDirPage.ID, 'Output folder',
    'Where should your split songs go?',
    'Each song gets its own folder here with its stems and REAPER project. Setup never deletes this folder, even when you uninstall.',
    False, 'New Folder');
  OutDirPage.Add('Output folder:');

  Defaults := SettingsFile;
  ModelDirPage.Values[0] := GetParam('MODELDIR');
  if ModelDirPage.Values[0] = '' then ModelDirPage.Values[0] := JsonRead(Defaults, 'model_folder');
  if ModelDirPage.Values[0] = '' then ModelDirPage.Values[0] := DataRoot + '\models';
  OutDirPage.Values[0] := GetParam('OUTDIR');
  if OutDirPage.Values[0] = '' then OutDirPage.Values[0] := JsonRead(Defaults, 'output_folder');
  if OutDirPage.Values[0] = '' then OutDirPage.Values[0] := ExpandConstant('{%USERPROFILE}\Music\Stem Splitter');

  CheckPage := CreateCustomPage(wpSelectTasks, 'System check',
    'Setup checks your graphics card and free disk space.');
  GpuTitle := TNewStaticText.Create(CheckPage);
  GpuTitle.Parent := CheckPage.Surface;
  GpuTitle.Caption := 'Graphics card';
  GpuTitle.Font.Style := [fsBold];
  GpuTitle.Top := 0;
  GpuText := TNewStaticText.Create(CheckPage);
  GpuText.Parent := CheckPage.Surface;
  GpuText.WordWrap := True;
  GpuText.Left := 0;
  GpuText.Top := ScaleY(22);
  GpuText.Width := CheckPage.SurfaceWidth;
  GpuText.Height := ScaleY(56);
  GpuText.AutoSize := False;
  DiskTitle := TNewStaticText.Create(CheckPage);
  DiskTitle.Parent := CheckPage.Surface;
  DiskTitle.Caption := 'Free disk space';
  DiskTitle.Font.Style := [fsBold];
  DiskTitle.Top := ScaleY(96);
  DiskText := TNewStaticText.Create(CheckPage);
  DiskText.Parent := CheckPage.Surface;
  DiskText.WordWrap := True;
  DiskText.Left := 0;
  DiskText.Top := ScaleY(118);
  DiskText.Width := CheckPage.SurfaceWidth;
  DiskText.Height := ScaleY(110);
  DiskText.AutoSize := False;

  DownloadPage := CreateDownloadPage('Downloading', 'Setup is downloading the files Stem Splitter needs.', @OnDownloadProgress);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
  PackagePage := CreateOutputMarqueeProgressPage('Installing Python and packages',
    'This is the longest step (about 3 GB of downloads). The lines below are uv working; it has not frozen.');

  DetectGpu;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = CheckPage.ID then
    RefreshCheckPage
  else if CurPageID = wpFinished then begin
    if InstallError <> '' then
      WizardForm.FinishedLabel.Caption := 'Stem Splitter was not fully installed.' + #13#10#13#10 + InstallError + #13#10#13#10 +
        'Run Setup again to retry: files that were already downloaded are kept and skipped.'
    else if SmokeResult <> '' then
      WizardForm.FinishedLabel.Caption := 'Setup has installed Stem Splitter on your computer.' + #13#10#13#10 + SmokeResult;
  end;
end;

function BadCmdChars(const S: String): Boolean;
begin
  Result := (Pos('%', S) > 0) or (Pos('&', S) > 0) or (Pos('^', S) > 0) or (Pos('!', S) > 0) or (Pos('"', S) > 0);
end;

function CheckFolder(const What, Path: String): Boolean;
begin
  Result := False;
  if (Trim(Path) = '') or (ExtractFileDrive(Path) = '') then
    MsgBox('Please enter a full folder path for the ' + What + ' folder, for example C:\Stem Splitter.', mbError, MB_OK)
  else
    Result := True;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then begin
    if BadCmdChars(WizardDirValue) then begin
      MsgBox('The program folder cannot contain the characters % & ^ ! or ". Please choose another folder.', mbError, MB_OK);
      Result := False;
    end;
  end else if CurPageID = ModelDirPage.ID then
    Result := CheckFolder('model', ModelDirPage.Values[0])
  else if CurPageID = OutDirPage.ID then
    Result := CheckFolder('output', OutDirPage.Values[0])
  else if CurPageID = CheckPage.ID then begin
    RefreshCheckPage;
    if not DiskOk then begin
      MsgBox('There is not enough free disk space for the installation. See the System check page.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

// Silent installs skip the wizard pages, so repeat the disk check here.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Ok: Boolean;
begin
  Result := '';
  if not CheckFolder('model', ModelDirPage.Values[0]) then begin
    Result := 'The model folder is not a valid path.';
    Exit;
  end;
  Ok := True;
  DiskLine('Program', WizardDirValue, Ok);
  DiskLine('Models', ModelDirPage.Values[0], Ok);
  DiskLine('Temporary files', ExpandConstant('{tmp}'), Ok);
  if not Ok then
    Result := 'There is not enough free disk space. Setup needs about 12 GB for the program, room for the missing models in the model folder, and about 2.3 GB of temporary space.';
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
var
  Missing: Integer;
begin
  Missing := MissingModelCount(ModelDirPage.Values[0]);
  Result := 'Program folder:' + NewLine + Space + WizardDirValue + NewLine + NewLine +
    'Model folder:' + NewLine + Space + ModelDirPage.Values[0] + NewLine +
    Space + IntToStr(Missing) + ' of ' + IntToStr(ManifestCount) + ' model files to download (' +
    FormatBytes(MissingModelBytes(ModelDirPage.Values[0])) + ')' + NewLine + NewLine +
    'Output folder:' + NewLine + Space + OutDirPage.Values[0] + NewLine + NewLine +
    'Also downloaded: Python packages (about 3 GB), Python 3.12, ffmpeg (about 80 MB).';
  if MemoTasksInfo <> '' then Result := Result + NewLine + NewLine + MemoTasksInfo;
end;

// ---------- install steps (run after the files are copied) ----------

procedure Fail(const Msg: String);
begin
  RaiseException(Msg);
end;

// Downloads one file to {tmp}, retrying a couple of times. Raises on failure or cancel.
procedure DownloadToTemp(const Url, FileName, Sha256, Caption: String);
var
  Attempt: Integer;
  Done: Boolean;
  Err: String;
begin
  Done := False;
  Attempt := 0;
  while not Done do begin
    Attempt := Attempt + 1;
    DownloadPage.Clear;
    DownloadPage.Add(Url, FileName, Sha256);
    DownloadPage.SetText(Caption, '');
    try
      DownloadPage.Download;
      Done := True;
    except
      if DownloadPage.AbortedByUser then Fail('Cancelled.');
      Err := GetExceptionMessage;
      Log(Format('Download of %s failed (attempt %d): %s', [FileName, Attempt, Err]));
      if Attempt >= 3 then Fail('Could not download ' + FileName + ': ' + Err);
    end;
  end;
end;

procedure InstallModels;
var
  I, N, Idx: Integer;
  Dir, Src, Dst: String;
begin
  Dir := ModelDirPage.Values[0];
  if not ForceDirectories(Dir) then Fail('Could not create the model folder ' + Dir);
  OverallBase := 0;
  OverallTotal := MissingModelBytes(Dir);
  N := MissingModelCount(Dir);
  Idx := 0;
  for I := 0 to ManifestCount - 1 do begin
    if ModelPresent(Dir, I) then begin
      Log('Model already present, skipped: ' + MFile[I]);
      Continue;
    end;
    Idx := Idx + 1;
    OverallLabel := Format('Model %d of %d: %s', [Idx, N, MFile[I]]);
    if MMutable[I] then
      DownloadToTemp(MUrl[I], MFile[I], '', OverallLabel)   // tracks a branch upstream: no fixed checksum
    else
      DownloadToTemp(MUrl[I], MFile[I], MSha[I], OverallLabel);
    Src := ExpandConstant('{tmp}\') + MFile[I];
    Dst := AddBackslash(Dir) + MFile[I];
    // Move it into place right away so the temp folder only ever holds one model.
    if FileExists(Dst) then DeleteFile(Dst);
    if not RenameFile(Src, Dst) then begin
      if not CopyFile(Src, Dst, False) then Fail('Could not write ' + Dst);
      DeleteFile(Src);
    end;
    RecordInstalledModel(Dst);
    OverallBase := OverallBase + MSize[I];
  end;
  OverallTotal := 0;
end;

procedure Ignore(const S: String; const Error, FirstLine: Boolean);
begin
  Log('exec: ' + S);
end;

procedure InstallFfmpeg;
var
  FfDir, Zip: String;
  ResultCode: Integer;
begin
  FfDir := ExpandConstant('{app}\ffmpeg');
  Zip := ExpandConstant('{tmp}\ffmpeg.zip');
  OverallTotal := 0;
  DownloadToTemp(FfmpegUrl, 'ffmpeg.zip', '', 'ffmpeg (LGPL build)');
  DownloadPage.SetText('Unpacking ffmpeg', '');
  DelTree(FfDir, True, True, True);
  if not ForceDirectories(FfDir) then Fail('Could not create ' + FfDir);
  // The shared build keeps its DLLs next to ffmpeg.exe: take the whole bin folder (and the licence texts).
  ExecAndLogOutput(ExpandConstant('{sys}\tar.exe'),
    '-xf ' + AddQuotes(Zip) + ' -C ' + AddQuotes(FfDir) + ' --strip-components=1 "*/bin/*" "*/LICENSE*"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode, @Ignore);
  DeleteFile(Zip);
  if not FileExists(FfDir + '\bin\ffmpeg.exe') then
    Fail('ffmpeg did not unpack correctly (ResultCode ' + IntToStr(ResultCode) + ').');
end;

procedure UvLog(const S: String; const Error, FirstLine: Boolean);
var
  L: String;
begin
  L := Trim(S);
  Log('uv: ' + L);
  if L = '' then Exit;
  if Pos('STEP ', L) = 1 then begin
    UvLine := Copy(L, 6, MaxInt);
    L := '';
  end else if Length(L) > 110 then
    L := Copy(L, 1, 107) + '...';
  PackagePage.SetText(UvLine, L);
  PackagePage.Animate;
end;

function EnvIsCurrent(const Marker, Req: String): Boolean;
var
  Raw: AnsiString;
begin
  Result := FileExists(ExpandConstant('{app}\env\Scripts\python.exe')) and LoadStringFromFile(Marker, Raw) and
            (Trim(String(Raw)) = GetSHA256OfFile(Req));
end;

procedure InstallEnvironment;
var
  App, Uv, Req, Marker, Cmd: String;
  ResultCode: Integer;
begin
  App := ExpandConstant('{app}');
  Uv := App + '\tools\uv.exe';
  Req := App + '\requirements\windows-cuda.txt';
  Marker := App + '\env\.setup-complete';
  if EnvIsCurrent(Marker, Req) then begin
    Log('Python environment already complete for these requirements; skipped.');
    Exit;
  end;
  DelTree(App + '\env', True, True, True);  // a previous attempt may have stopped part-way
  UvLine := 'Starting';
  PackagePage.SetText(UvLine, '');
  PackagePage.Show;
  try
    // uv writes to a cache inside the install drive (copied, not linked, so the environment is self-contained);
    // the cache is deleted afterwards. cmd /S /C "..." strips only the outer quotes.
    Cmd := '/S /C "set "UV_PYTHON_INSTALL_DIR=' + App + '\python" && set "UV_CACHE_DIR=' + App + '\_uvcache" && ' +
      'set "UV_NO_PROGRESS=1" && set "UV_NO_CONFIG=1" && set "UV_HTTP_TIMEOUT=300" && set "PYTHONUTF8=1" && ' +
      'echo STEP Step 1 of 3: installing Python ' + PythonVersion + ' && ' +
      AddQuotes(Uv) + ' python install ' + PythonVersion + ' && ' +
      'echo STEP Step 2 of 3: creating the Python environment && ' +
      AddQuotes(Uv) + ' venv ' + AddQuotes(App + '\env') + ' --python ' + PythonVersion + ' --managed-python && ' +
      'echo STEP Step 3 of 3: installing packages, about 3 GB && ' +
      AddQuotes(Uv) + ' pip install --python ' + AddQuotes(App + '\env\Scripts\python.exe') + ' ' + PipFlags +
      ' -r ' + AddQuotes(Req) + '"';
    Log('Running: ' + ExpandConstant('{cmd}') + ' ' + Cmd);
    if not ExecAndLogOutput(ExpandConstant('{cmd}'), Cmd, App, SW_HIDE, ewWaitUntilTerminated, ResultCode, @UvLog) then
      Fail('Could not start uv.');
    if ResultCode <> 0 then
      Fail('Installing Python and the packages failed (uv exit code ' + IntToStr(ResultCode) + '). The last lines of uv''s output are in the setup log.');
    SaveStringToFile(Marker, GetSHA256OfFile(Req), False);
    DelTree(App + '\_uvcache', True, True, True);
  finally
    PackagePage.Hide;
  end;
end;

procedure WriteSettings;
var
  Text: String;
  Installed: Boolean;
begin
  if not ForceDirectories(DataRoot) then Fail('Could not create ' + DataRoot);
  if not ForceDirectories(OutDirPage.Values[0]) then Fail('Could not create the output folder ' + OutDirPage.Values[0]);
  Installed := FileExists(InstalledListFile);
  Text := '{' + #13#10 +
    '  "output_folder": ' + JsonStr(OutDirPage.Values[0]) + ',' + #13#10 +
    '  "model_folder": ' + JsonStr(ModelDirPage.Values[0]) + ',' + #13#10 +
    '  "models_installed_by_setup": ';
  if Installed then Text := Text + 'true' else Text := Text + 'false';
  Text := Text + #13#10 + '}' + #13#10;
  if not SaveStringToFile(SettingsFile, Text, False) then Fail('Could not write ' + SettingsFile);
end;

var
  SmokeOut: String;

procedure SmokeLog(const S: String; const Error, FirstLine: Boolean);
begin
  Log('smoke: ' + S);
  if Pos('SMOKE ', Trim(S)) = 1 then SmokeOut := Trim(S);
end;

procedure FfmpegLog(const S: String; const Error, FirstLine: Boolean);
begin
  Log('ffmpeg: ' + S);
  SmokeOut := SmokeOut + S + #10;
end;

procedure SmokeTest;
var
  Py, Script, Ff: String;
  ResultCode: Integer;
begin
  // 1. ffmpeg runs and is not a GPL build.
  Ff := ExpandConstant('{app}\ffmpeg\bin\ffmpeg.exe');
  SmokeOut := '';
  ExecAndLogOutput(Ff, '-version', '', SW_HIDE, ewWaitUntilTerminated, ResultCode, @FfmpegLog);
  if (Pos('ffmpeg version', SmokeOut) = 0) then Fail('ffmpeg does not start after unpacking.');
  if (Pos('--enable-gpl', SmokeOut) > 0) or (Pos('--enable-nonfree', SmokeOut) > 0) then begin
    DelTree(ExpandConstant('{app}\ffmpeg'), True, True, True);
    Fail('The downloaded ffmpeg is a GPL or non-free build, which this installer does not use. It was removed.');
  end;

  // 2. The environment can import the libraries; report whether CUDA is available.
  Py := ExpandConstant('{app}\env\Scripts\python.exe');
  Script := ExpandConstant('{tmp}\smoke.py');
  SaveStringToFile(Script,
    'import sys' + #13#10 +
    'try:' + #13#10 +
    '    import torch' + #13#10 +
    '    import audio_separator.separator' + #13#10 +
    '    cuda = torch.cuda.is_available()' + #13#10 +
    '    dev = torch.cuda.get_device_name(0) if cuda else ""' + #13#10 +
    '    print("SMOKE ok torch=%s cuda=%s device=%s" % (torch.__version__, cuda, dev))' + #13#10 +
    'except Exception as e:' + #13#10 +
    '    print("SMOKE fail %s" % e)' + #13#10 +
    '    sys.exit(1)' + #13#10, False);
  SmokeOut := '';
  ExecAndLogOutput(Py, '-I ' + AddQuotes(Script), ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, ResultCode, @SmokeLog);
  DeleteFile(Script);
  if (ResultCode <> 0) or (Pos('SMOKE ok', SmokeOut) <> 1) then
    Fail('The Python environment did not pass its self-test (' + SmokeOut + ').');
  if Pos('cuda=True', SmokeOut) > 0 then
    SmokeResult := 'Self-test passed: the GPU is available (' + Copy(SmokeOut, Pos('device=', SmokeOut) + 7, MaxInt) + ').'
  else
    SmokeResult := 'Self-test passed, but CUDA is not available, so splitting will run on the processor and be very slow. Updating the NVIDIA driver usually fixes this.';
end;

procedure RunSetupSteps;
begin
  DownloadPage.Show;
  try
    InstallModels;
    InstallFfmpeg;
  finally
    DownloadPage.Hide;
  end;
  InstallEnvironment;
  WriteSettings;
  SmokeTest;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    try
      RunSetupSteps;
    except
      InstallError := GetExceptionMessage;
      Log('Install error: ' + InstallError);
      // Silent installs have no Finish page to show this on: fail loudly so the caller sees a non-zero exit code.
      if WizardSilent then RaiseException(InstallError);
    end;
  end;
end;

// ---------- uninstall ----------

procedure DeleteInstalledModels;
var
  L: TStringList;
  I, Removed: Integer;
  F: String;
  Dirs: TStringList;
  Total: Int64;
  Size: Int64;
begin
  if not FileExists(InstalledListFile) then Exit;
  L := TStringList.Create;
  Dirs := TStringList.Create;
  try
    L.LoadFromFile(InstalledListFile);
    Total := 0;
    for I := 0 to L.Count - 1 do begin
      F := Trim(L[I]);
      // Only files whose names are in the download list, that Setup recorded, and that still exist.
      if (F <> '') and InManifest(ExtractFileName(F)) and FileSize64(F, Size) then Total := Total + Size;
    end;
    if Total = 0 then Exit;
    if UninstallSilent then begin
      if not HasSwitch('DELETEMODELS') then Exit;
    end else if MsgBox('Setup downloaded separation models (' + FormatBytes(Total) + ') into your model folder.' + #13#10#13#10 +
        'Delete those files too? Only the files Setup downloaded are removed; other files in that folder are kept.' + #13#10 +
        'Choose No to keep them (a reinstall will then not need to download them again).',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
    Removed := 0;
    for I := 0 to L.Count - 1 do begin
      F := Trim(L[I]);
      if (F <> '') and InManifest(ExtractFileName(F)) and FileExists(F) then begin
        if DeleteFile(F) then Removed := Removed + 1;
        if Dirs.IndexOf(ExtractFilePath(F)) < 0 then Dirs.Add(ExtractFilePath(F));
      end;
    end;
    Log('Removed ' + IntToStr(Removed) + ' model files');
    // Remove the folder only if it is now empty (RemoveDir never deletes a folder with anything in it).
    for I := 0 to Dirs.Count - 1 do
      RemoveDir(RemoveBackslash(Dirs[I]));
  finally
    L.Free;
    Dirs.Free;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then begin
    LoadManifest;
    DeleteInstalledModels;
    // The app's own data: work files, logs and settings. Never the output folder.
    DelTree(DataRoot + '\work', True, True, True);
    DelTree(DataRoot + '\logs', True, True, True);
    DeleteFile(DataRoot + '\settings.json');
    DeleteFile(DataRoot + '\settings.json.tmp');
    RemoveDir(DataRoot);  // only if empty, e.g. a kept default model folder stays
  end;
end;
