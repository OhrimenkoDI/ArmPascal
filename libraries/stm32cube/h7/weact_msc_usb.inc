type
  TMSCUsbStats = record
    Resets, Setups, Configs, GetLuns, Commands, Good, Failed, Reads, ReadBytes,
    PhaseErrors, ClassResets, LastSetup, LastOp, LastStatus, Stalls: LongWord;
    Trace: array[0..31] of LongWord;
    Control: array[0..7] of LongWord;
    PerLun: array[0..1] of record
      Commands, Good, Failed, Reads, ReadBytes, Capacity, WriteAttempts: LongWord;
    end;
    Errors: array[0..31] of LongWord;
  end;

var
  MSCUsbStats: TMSCUsbStats;

function MSCUsbStart: HAL_StatusTypeDef;
procedure MSCUsbPoll;
procedure MSCUsbStop;

{$ifndef DUAL_NOR}
{ Keep the original SD entry points. }
type TSDUsbStats = TMSCUsbStats;
var SDUsbStats: TSDUsbStats absolute MSCUsbStats;
function SDUsbStart: HAL_StatusTypeDef;
procedure SDUsbPoll;
procedure SDUsbStop;
{$endif}

implementation

uses stm32h743xx, weact_msc_scsi,
  {$ifdef SD_USB_TIMING}sd_usb_timing,{$endif}
  {$ifdef DUAL_NOR}weact_nor_bot{$else}weact_sd_bot{$endif};

const
  Device: array[0..17] of Byte = (18,1,0,2,0,0,0,64,$83,$04,$2A,$57,0,2,1,2,3,1);
  Config: array[0..31] of Byte = (
    9,2,32,0,1,1,0,$80,50,
    9,4,0,0,2,8,6,$50,0,
    7,5,$81,2,64,0,0, 7,5,1,2,64,0,0);
  Language: array[0..3] of Byte = (4,3,9,4);

var
  B: TBot;
  Active, InFlight: Boolean;
  Reply: TUSBPacket;
  Serial: string[12];
  CurrentCommand: LongWord;

procedure Reset;
begin
  Active := False;
  InFlight := False;
  BotReset(B);
  Inc(MSCUsbStats.Resets);
end;

procedure TextReply(const Value: ShortString; Requested: Word);
var I: Word;
begin
  Reply[0] := 2+Length(Value)*2;
  Reply[1] := 3;
  for I := 1 to Length(Value) do
  begin
    Reply[I*2] := Ord(Value[I]);
    Reply[I*2+1] := 0;
  end;
  USB_Reply(@Reply[0], Reply[0], Requested);
end;

procedure InitSerial;
const Hex = '0123456789ABCDEF';
var
  S: string[12];
  I: Byte;
  V: LongWord;
begin
  S := SerialTemplate;
  V := READ_REG($1FF1E800) xor READ_REG($1FF1E808);
  for I := 0 to 7 do S[12-I] := Hex[1+((V shr (I*4)) and 15)];
  V := READ_REG($1FF1E804);
  S[3] := Hex[1+((V shr 28) and 15)];
  S[4] := Hex[1+((V shr 24) and 15)];
  Serial := S;
end;

procedure Stall;
begin
  Inc(MSCUsbStats.Stalls);
  USB_StallControl;
end;

procedure Setup(const R: TUSBSetup);
var
  Request: Word;
  Pipe: Byte;
  Ep: Boolean;
begin
  Request := (Word(R.RequestType) shl 8) or R.Request;
  Inc(MSCUsbStats.Setups);
  MSCUsbStats.LastSetup := (LongWord(Request) shl 16) or R.Value;
  if MSCUsbStats.Setups <= 8 then MSCUsbStats.Control[MSCUsbStats.Setups-1] := MSCUsbStats.LastSetup;
  Ep := Active and ((R.Index = 1) or (R.Index = $81));
  Reply[0] := 0;
  Reply[1] := 0;
  case Request of
    $8006:
      case R.Value of
        $0100: USB_Reply(@Device[0], SizeOf(Device), R.Length);
        $0200: USB_Reply(@Config[0], SizeOf(Config), R.Length);
        $0300: USB_Reply(@Language[0], SizeOf(Language), R.Length);
        $0301: TextReply('WeAct', R.Length);
        $0302: TextReply(UsbProduct, R.Length);
        $0303: TextReply(Serial,R.Length);
        else Stall;
      end;
    $0005:
      if not Active and (R.Value < 128) and (R.Index = 0) and (R.Length = 0) then
      begin
        { STM32 OTG FS latches DAD for the status stage (Cube USBD_SetAddress). }
        MODIFY_REG($40080800, $7F0, LongWord(R.Value) shl 4);
        USB_Reply(nil,0,0);
      end else Stall;
    $0009:
      if (R.Value <= 1) and (R.Index = 0) and (R.Length = 0) then
      begin
        if Active then USB_CloseDataEndpoint;
        BotReset(B);
        B.Session.Serial := Serial;
        InFlight := False;
        Active := R.Value = 1;
        if Active then
        begin
          USB_OpenDataEndpoint(1,2);
          Inc(MSCUsbStats.Configs);
        end;
        USB_Reply(nil,0,0);
      end else Stall;
    $8008:
      begin
        Reply[0] := Ord(Active);
        USB_Reply(@Reply[0],1,R.Length);
      end;
    $8000, $8100, $8200:
      if ((Request = $8000) and (R.Index = 0)) or
         ((Request = $8100) and Active and (R.Index = 0)) or
         ((Request = $8200) and (Ep or (R.Index = 0) or (R.Index = $80))) then
      begin
        if Ep then Reply[0] := Ord(USB_EndpointHalted(Byte(R.Index)));
        USB_Reply(@Reply[0],2,R.Length);
      end else Stall;
    $0201, $0203:
      if Ep and (R.Value = 0) and (R.Length = 0) then
      begin
        if R.Index = 1 then Pipe := botHaltOut else Pipe := botHaltIn;
        if Request = $0201 then BotClear(B,Pipe);
        USB_SetEndpointHalt(Byte(R.Index), (Request = $0203) or ((B.Halt and Pipe) <> 0));
        USB_Reply(nil,0,0);
      end else Stall;
    $810A:
      if Active and (R.Index = 0) and (R.Value = 0) and (R.Length = 1) then
        USB_Reply(@Reply[0],1,1) else Stall;
    $010B:
      if Active and (R.Index = 0) and (R.Value = 0) and (R.Length = 0) then
        USB_Reply(nil,0,0) else Stall;
    $A1FE:
      if Active and (R.Index = 0) and (R.Value = 0) and (R.Length = 1) then
      begin
        Inc(MSCUsbStats.GetLuns);
        Reply[0] := botMaxLun;
        USB_Reply(@Reply[0],1,1);
      end else Stall;
    $21FF:
      if Active and (R.Index = 0) and (R.Value = 0) and (R.Length = 0) then
      begin
        Inc(MSCUsbStats.ClassResets);
        InFlight := False;
        BotClassReset(B);
        USB_CloseDataEndpoint;
        USB_OpenDataEndpoint(1,2);
        USB_Reply(nil,0,0);
      end else Stall;
    else Stall;
  end;
end;

procedure PacketOut(Endpoint: Byte; const Packet: TUSBPacket; Count: Word);
var N: LongWord;
begin
  if (Endpoint <> 1) or not Active then Exit;
  if (B.Phase = botIdle) and (Count = 31) then
  begin
    {$ifdef SD_USB_TIMING}
    if Packet[15] = $28 then TimingRead((LongWord(Packet[22]) shl 8) or Packet[23]);
    {$endif}
    N := MSCUsbStats.Commands;
    if N <= High(MSCUsbStats.Trace) then
      MSCUsbStats.Trace[N] := Packet[15] or (LongWord(Packet[14]) shl 8) or
        (LongWord(Packet[16]) shl 16) or (LongWord(Packet[17]) shl 24);
    CurrentCommand := Packet[15] or (LongWord(Packet[16]) shl 8) or
      (LongWord(Packet[17]) shl 16) or (LongWord(Packet[13]) shl 24);
    MSCUsbStats.LastOp := Packet[15];
    Inc(MSCUsbStats.Commands);
    if Packet[13] <= botMaxLun then
    begin
      Inc(MSCUsbStats.PerLun[Packet[13]].Commands);
      if Packet[15] = $2A then Inc(MSCUsbStats.PerLun[Packet[13]].WriteAttempts);
      { A different VPD 80 serial per NOR logical unit. }
      if botMaxLun > 0 then B.Session.Serial[2] := Chr(Ord('6')+Packet[13]);
    end;
  end;
  BotReceive(B, @Packet[0], Count);
end;

procedure MSCUsbPoll;
var
  P: PByte;
  N: Byte;
begin
  USB_Poll;
  if not Active then Exit;
  if InFlight and not USB_IsInBusy(1) then
  begin
    InFlight := False;
    if B.Phase = botStatus then
    begin
      MSCUsbStats.LastStatus := B.Status[12];
      case B.Status[12] of
        0: begin
          Inc(MSCUsbStats.Good);
          Inc(MSCUsbStats.PerLun[B.Session.Lun].Good);
          if MSCUsbStats.LastOp = $25 then Inc(MSCUsbStats.PerLun[B.Session.Lun].Capacity);
          if MSCUsbStats.LastOp = $28 then
          begin
            {$ifdef SD_USB_TIMING}TimingDone;{$endif}
            Inc(MSCUsbStats.Reads);
            Inc(MSCUsbStats.PerLun[B.Session.Lun].Reads);
          end;
        end;
        1: begin
          if MSCUsbStats.Failed <= High(MSCUsbStats.Errors) then
            MSCUsbStats.Errors[MSCUsbStats.Failed] := CurrentCommand;
          Inc(MSCUsbStats.Failed);
          Inc(MSCUsbStats.PerLun[B.Session.Lun].Failed);
        end;
        2: Inc(MSCUsbStats.PhaseErrors);
      end;
    end
    else if B.Session.Plan.Action = scRead then
    begin
      Inc(MSCUsbStats.ReadBytes, B.Pending);
      Inc(MSCUsbStats.PerLun[B.Session.Lun].ReadBytes, B.Pending);
    end;
    BotAck(B);
  end;
  if not InFlight and not USB_EndpointHalted($81) then
  begin
    N := BotNextIn(B, P);
    if N <> 0 then InFlight := USB_Send(1, P, N);
  end;
  if ((B.Halt and botHaltIn) <> 0) and not USB_EndpointHalted($81) then
    USB_SetEndpointHalt($81,True);
  if ((B.Halt and botHaltOut) <> 0) and not USB_EndpointHalted(1) then
    USB_SetEndpointHalt(1,True);
  if BotCanReceive(B) and not USB_EndpointHalted(1) then USB_ArmOut(1);
end;

function MSCUsbStart: HAL_StatusTypeDef;
begin
  InitSerial;
  Reset;
  MSCUsbStats := Default(TMSCUsbStats);
  USB_OnSetup := @Setup;
  USB_OnReset := @Reset;
  USB_OnOut := @PacketOut;
  Result := USB_Init;
end;

procedure MSCUsbStop;
begin
  USB_Disconnect;
  USB_CloseDataEndpoint;
  Active := False;
  InFlight := False;
  BotReset(B);
end;

{$ifndef DUAL_NOR}
function SDUsbStart: HAL_StatusTypeDef;
begin
  Result := MSCUsbStart;
end;

procedure SDUsbPoll;
begin
  MSCUsbPoll;
end;

procedure SDUsbStop;
begin
  MSCUsbStop;
end;
{$endif}
