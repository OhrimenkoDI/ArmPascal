unit MikroCAN1F767;
{$mode objfpc}{$H-}{$B-}{$J-}
{$ifndef FPC_MCU_STM32F767ZI}
  {$fatal MikroCAN1F767 requires STM32F767ZI}
{$endif}

interface

const
  _GPIO_MODULE_CAN1_PD01: Byte = 0;
  _CAN_OperatingMode_Initialization = 0;
  _CAN_OperatingMode_Normal = 1;
  _CAN_FILTER_ENABLED = $F7;
  _CAN_TX_STD_FRAME = $FF;
  _CAN_TX_XTD_FRAME = $FB;
  _CAN_TX_NO_RTR_FRAME = $FF;
  _CAN_CONFIG_AUTOMATIC_RETRANSMISSION = $FFFFFFFF;
  _CAN_CONFIG_RX_FIFO_NOT_LOCKED_ON_OVERRUN = $FFFFFFFF;
  _CAN_CONFIG_TIME_TRIGGERED_MODE_DISABLED = $FFFFFFFF;
  _CAN_CONFIG_TX_FIFO_PRIORITY_BY_IDINTIFIER = $FFFFFFFF;
  _CAN_CONFIG_WAKE_UP = $FFFFFFFF;

procedure CAN1InitializeAdvanced(SyncJump, Prescaler, Phase1, Phase2, Propagation: Word;
                                 Flags: LongWord; Module: Pointer);
procedure CAN1SetOperationMode(Mode: Byte);
procedure CANSetFilter(Bank: Byte; Value: LongWord; Flags: Byte);
procedure CANSetMask(Bank: Byte; Value: LongWord; Flags: Byte);
function CAN1Read(Fifo: Byte; var Identifier: LongWord; var Buffer: array of Byte;
                  var DataLength: Word; var Flags: LongWord): Byte;
function CAN1Write(Identifier: LongWord; const Buffer: array of Byte;
                   DataLength: Byte; Flags: LongWord): Byte;

implementation

const
  RccAhb1Enr = $40023830;
  RccApb1Enr = $40023840;
  CanClock = $02000000;
  GpioDClock = 8;
  GpioD = $40020C00;
  Base = $40006400;
  CanMcr = Base;
  CanMsr = Base+$04;
  CanTsr = Base+$08;
  Fifo0 = Base+$0C;
  CanBtr = Base+$1C;
  TxMailbox0 = Base+$180;
  RxMailbox0 = Base+$1B0;
  FilterMaster = Base+$200;
  FilterMode = Base+$204;
  FilterScale = Base+$20C;
  FilterFifo = Base+$214;
  FilterActive = Base+$21C;
  FilterWords = Base+$240;
  MailboxStride = 16;
  RequestInit = 1;
  RequestSleep = 2;
  InitMask = RequestInit or RequestSleep;
  InitAck = 1;
  ConfigMask = $FC;
  Extended = 4;
  Remote = 2;
  TxRequest = 1;
  TxEmpty0 = $04000000;
  ReleaseFifo = $20;
  PollLimit = 32768;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure UpdateField(Address, Mask, Value: LongWord);
begin
  StoreRegister(Address, (LoadRegister(Address) and not Mask) or Value);
end;

function SwitchMode(Init: Boolean): Boolean;
var Wanted, Attempt: LongWord;
begin
  Wanted := Ord(Init);
  UpdateField(CanMcr, InitMask, Wanted);
  for Attempt := 1 to PollLimit do
    if LoadRegister(CanMsr) and InitMask = Wanted then Exit(True);
  Result := False;
end;

procedure CAN1SetOperationMode(Mode: Byte);
begin
  if Mode > _CAN_OperatingMode_Normal then Halt(214);
  SwitchMode(Mode = _CAN_OperatingMode_Initialization);
end;

procedure CAN1InitializeAdvanced(SyncJump, Prescaler, Phase1, Phase2, Propagation: Word;
                                 Flags: LongWord; Module: Pointer);
var Segment1, Timing: LongWord;
begin
  Segment1 := LongWord(Phase1) + Propagation;
  if (Module <> @_GPIO_MODULE_CAN1_PD01) or (Flags <> $FFFFFFFF) or
     (SyncJump < 1) or (SyncJump > 4) or (SyncJump > Phase2) or
     (Prescaler < 1) or (Prescaler > 1024) or (Segment1 < 1) or (Segment1 > 16) or
     (Phase2 < 1) or (Phase2 > 8) then Halt(214);

  UpdateField(RccApb1Enr, CanClock, CanClock);
  UpdateField(RccAhb1Enr, GpioDClock, GpioDClock);
  if LoadRegister(RccAhb1Enr) and GpioDClock = 0 then Exit;
  UpdateField(GpioD+$04, $03, 0);
  UpdateField(GpioD+$08, $0F, $0F);
  UpdateField(GpioD+$0C, $0F, 0);
  UpdateField(GpioD+$20, $FF, $99);
  UpdateField(GpioD, $0F, $0A);

  if not SwitchMode(True) then Exit;
  UpdateField(CanMcr, ConfigMask, 0);
  Timing := (LongWord(SyncJump-1) shl 24) or (LongWord(Phase2-1) shl 20) or
            ((Segment1-1) shl 16) or LongWord(Prescaler-1);
  StoreRegister(CanBtr, Timing);
  SwitchMode(False);
end;

procedure ConfigureFilter(Bank: Byte; Value: LongWord; Flags: Byte; IsMask: Boolean);
var Mask, Offset: LongWord;
begin
  if (Bank > 13) or (Flags <> _CAN_FILTER_ENABLED) then Halt(214);
  if LoadRegister(CanMsr) and InitAck = 0 then Exit;
  Mask := LongWord(1) shl Bank;
  Offset := LongWord(Bank)*8+Ord(IsMask)*4;
  UpdateField(FilterMaster, 1, 1);
  UpdateField(FilterActive, Mask, 0);
  UpdateField(FilterScale, Mask, Mask);
  StoreRegister(FilterWords+Offset, Value);
  UpdateField(FilterMode, Mask, 0);
  UpdateField(FilterFifo, Mask, 0);
  UpdateField(FilterActive, Mask, Mask);
  UpdateField(FilterMaster, 1, 0);
end;

procedure CANSetFilter(Bank: Byte; Value: LongWord; Flags: Byte);
begin
  ConfigureFilter(Bank, Value, Flags, False);
end;

procedure CANSetMask(Bank: Byte; Value: LongWord; Flags: Byte);
begin
  ConfigureFilter(Bank, Value, Flags, True);
end;

function CAN1Read(Fifo: Byte; var Identifier: LongWord; var Buffer: array of Byte;
                  var DataLength: Word; var Flags: LongWord): Byte;
var Status, Mailbox, RawId, LowData, HighData, I: LongWord;
begin
  if (Fifo > 1) or (Length(Buffer) < 8) then Exit(0);
  Status := Fifo0+LongWord(Fifo)*4;
  if LoadRegister(Status) and 3 = 0 then Exit(0);
  Mailbox := RxMailbox0+LongWord(Fifo)*MailboxStride;
  RawId := LoadRegister(Mailbox);
  if RawId and Extended = 0 then
    Identifier := (RawId shr 21) and $7FF
  else
    Identifier := RawId shr 3;
  PByte(@Flags)^ := Byte(RawId and (Extended or Remote));
  PByte(@DataLength)^ := Byte(LoadRegister(Mailbox+4) and $0F);
  LowData := LoadRegister(Mailbox+8);
  HighData := LoadRegister(Mailbox+12);
  for I := 0 to 3 do begin
    Buffer[I] := Byte(LowData shr (I*8));
    Buffer[I+4] := Byte(HighData shr (I*8));
  end;
  StoreRegister(Status, ReleaseFifo);
  Result := 1;
end;

function CAN1Write(Identifier: LongWord; const Buffer: array of Byte;
                   DataLength: Byte; Flags: LongWord): Byte;
var Ready, Mailbox, RawId, LowData, HighData, I: LongWord;
begin
  if (DataLength > 8) or (Length(Buffer) < 8) then Exit($FF);
  Flags := not Flags and (Extended or Remote);
  if Flags and Extended = 0 then begin
    if Identifier > $7FF then Exit($FF);
    RawId := (Identifier shl 21) or Flags;
  end else begin
    if Identifier > $1FFFFFFF then Exit($FF);
    RawId := (Identifier shl 3) or Flags;
  end;
  Ready := LoadRegister(CanTsr);
  if Ready and TxEmpty0 <> 0 then Mailbox := TxMailbox0
  else if Ready and (TxEmpty0 shl 1) <> 0 then Mailbox := TxMailbox0+MailboxStride
  else if Ready and (TxEmpty0 shl 2) <> 0 then Mailbox := TxMailbox0+2*MailboxStride
  else Exit($FF);

  LowData := 0;
  HighData := 0;
  for I := 0 to 3 do begin
    LowData := LowData or (LongWord(Buffer[I]) shl (I*8));
    HighData := HighData or (LongWord(Buffer[I+4]) shl (I*8));
  end;
  StoreRegister(Mailbox+4, DataLength);
  StoreRegister(Mailbox+8, LowData);
  StoreRegister(Mailbox+12, HighData);
  StoreRegister(Mailbox, RawId or TxRequest);
  Result := Byte((Mailbox - TxMailbox0) shr 4);
end;

end.
