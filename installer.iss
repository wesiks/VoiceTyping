#define MyAppName "VoiceTyping"
#define MyAppVersion "3.0.0"

#define MyAppPublisher "VoiceTyping"
#define MyAppURL "https://github.com/wesiks/VoiceTyping"
#define MyAppExeName "VoiceTyping.exe"
#define FeedbackEmail "fasok2010@gmail.com"

[Setup]
AppId={{D3F9A1B2-56C7-498A-B871-38A2B9C89999}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DisableProgramGroupPage=yes
OutputDir=dist\installer
OutputBaseFilename=VoiceTyping_Setup
SetupIconFile=app.ico
WizardImageFile=assets\installer_wizard.bmp
WizardSmallImageFile=assets\installer_small.bmp
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\{#MyAppExeName},0

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Запускать приложение вместе с Windows"; GroupDescription: "Автозагрузка:"

[Files]
Source: "dist\VoiceTyping\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\VoiceTyping\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "app.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autoprograms}\VoiceTyping (Режим диагностики)"; Filename: "{app}\VoiceTyping_Debug.bat"; WorkingDir: "{app}"; IconFilename: "{app}\app.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; WorkingDir: "{app}"
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: autostart; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /F /IM VoiceTyping.exe /T"; Flags: runhidden; RunOnceId: "KillVoiceTyping"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "VoiceTyping"; Flags: dontcreatekey uninsdeletevalue

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{userappdata}\VoiceTyping"

[Code]
procedure InitializeWizard();
var
  AccentLine: TPanel;
begin
  try
    WizardForm.PageNameLabel.Font.Color := $001B7AFF;
    WizardForm.PageNameLabel.Font.Style := [fsBold];

    AccentLine := TPanel.Create(WizardForm);
    AccentLine.Parent := WizardForm.MainPanel;
    AccentLine.Left := 0;
    AccentLine.Top := WizardForm.MainPanel.Height - ScaleY(2);
    AccentLine.Width := WizardForm.MainPanel.Width;
    AccentLine.Height := ScaleY(2);
    AccentLine.BevelOuter := bvNone;
    AccentLine.Color := $001B7AFF;
  except
  end;
end;

function EscapeJsonString(const S: String): String;
var
  I: Integer;
  Ch: Char;
  Code: Integer;
begin
  Result := '';
  for I := 1 to Length(S) do
  begin
    Ch := S[I];
    Code := Ord(Ch);
    case Code of
      92: Result := Result + '\\';
      34: Result := Result + '\"';
      13: Result := Result + '\r';
      10: Result := Result + '\n';
      9:  Result := Result + '\t';
    else
      if Code >= 32 then
        Result := Result + Ch;
    end;
  end;
end;

function InitializeUninstall(): Boolean;
var
  Form: TSetupForm;
  LblTitle, LblReason, LblComment: TLabel;
  ComboReason: TNewComboBox;
  MemoComment: TNewMemo;
  BtnSubmit, BtnSkip: TNewButton;
  WinHttpReq: Variant;
  Payload: String;
begin
  Result := True;
  Form := CreateCustomForm(ScaleX(460), ScaleY(340), False, False);
  try
    Form.ClientWidth := ScaleX(460);
    Form.ClientHeight := ScaleY(340);
    Form.Caption := 'Удаление VoiceTyping';
    Form.Position := poScreenCenter;

    LblTitle := TLabel.Create(Form);
    LblTitle.Parent := Form;
    LblTitle.Left := ScaleX(24);
    LblTitle.Top := ScaleY(18);
    LblTitle.Width := ScaleX(410);
    LblTitle.Caption := 'Пожалуйста, расскажите, почему вы удаляете VoiceTyping?';
    LblTitle.Font.Style := [fsBold];
    LblTitle.Font.Size := 10;
    LblTitle.Font.Color := $001B7AFF;

    LblReason := TLabel.Create(Form);
    LblReason.Parent := Form;
    LblReason.Left := ScaleX(24);
    LblReason.Top := ScaleY(52);
    LblReason.Caption := 'Основная причина:';

    ComboReason := TNewComboBox.Create(Form);
    ComboReason.Parent := Form;
    ComboReason.Left := ScaleX(24);
    ComboReason.Top := ScaleY(74);
    ComboReason.Width := ScaleX(410);
    ComboReason.Style := csDropDownList;
    ComboReason.Items.Add('Сложно настроить / непонятно как получить API-ключ');
    ComboReason.Items.Add('Ошибки или неточности при распознавании речи');
    ComboReason.Items.Add('Приложение зависает или нестабильно работает');
    ComboReason.Items.Add('Не хватает нужных функций и настроек');
    ComboReason.Items.Add('Временное удаление / переустановка');
    ComboReason.Items.Add('Другая причина');
    ComboReason.ItemIndex := 0;

    LblComment := TLabel.Create(Form);
    LblComment.Parent := Form;
    LblComment.Left := ScaleX(24);
    LblComment.Top := ScaleY(116);
    LblComment.Caption := 'Что нам улучшить? (любые замечания или пожелания):';

    MemoComment := TNewMemo.Create(Form);
    MemoComment.Parent := Form;
    MemoComment.Left := ScaleX(24);
    MemoComment.Top := ScaleY(138);
    MemoComment.Width := ScaleX(410);
    MemoComment.Height := ScaleY(120);

    BtnSubmit := TNewButton.Create(Form);
    BtnSubmit.Parent := Form;
    BtnSubmit.Left := ScaleX(180);
    BtnSubmit.Top := ScaleY(280);
    BtnSubmit.Width := ScaleX(155);
    BtnSubmit.Height := ScaleY(32);
    BtnSubmit.Caption := 'Отправить отзыв и удалить';
    BtnSubmit.ModalResult := mrOk;
    BtnSubmit.Default := True;

    BtnSkip := TNewButton.Create(Form);
    BtnSkip.Parent := Form;
    BtnSkip.Left := ScaleX(345);
    BtnSkip.Top := ScaleY(280);
    BtnSkip.Width := ScaleX(90);
    BtnSkip.Height := ScaleY(32);
    BtnSkip.Caption := 'Пропустить';
    BtnSkip.ModalResult := mrCancel;

    if Form.ShowModal() = mrOk then
    begin
      try
        Payload := '{"reason":"' + EscapeJsonString(ComboReason.Text) + '","comment":"' + EscapeJsonString(MemoComment.Text) + '","version":"' + '{#MyAppVersion}' + '"}';
        WinHttpReq := CreateOleObject('WinHttp.WinHttpRequest.5.1');
        WinHttpReq.Open('POST', 'https://formsubmit.co/ajax/' + '{#FeedbackEmail}', False);
        WinHttpReq.SetRequestHeader('Content-Type', 'application/json');
        WinHttpReq.SetTimeouts(2000, 2000, 3000, 3000);
        WinHttpReq.Send(Payload);
      except
      end;
    end;
  finally
    Form.Free();
  end;
end;
