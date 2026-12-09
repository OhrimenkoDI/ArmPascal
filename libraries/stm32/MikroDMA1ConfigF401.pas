unit MikroDMA1ConfigF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMA1ConfigF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

type
  TDMA1StreamRegisters = record
    CR, NDTR, PAR, M0AR, M1AR, FCR: LongWord;
  end;

const
  APCDMA1AliasStride = SizeOf(TDMA1StreamRegisters) * 8;

var
  { Numeric absolute references preserve volatile accesses in the pinned compiler. }
  APCDMA1Streams: array[0..7] of TDMA1StreamRegisters absolute $40026010;
  APCDMA1BitAliases: array[0..7*APCDMA1AliasStride+31] of LongWord absolute $424C0200;

procedure APCEnableDMA1Clock;
procedure APCZeroDMA1Stream(Stream: LongWord);
procedure APCStopDMA1Stream(Stream: LongWord);
procedure APCStopDMA1StreamAt(Address: LongWord);
function APCReadDMA1StreamEnable(Stream: LongWord): LongWord;
procedure APCWriteDMA1ConfigBit(Stream, BitIndex, Value: LongWord);
procedure APCWriteDMA1ConfigBits(Stream: LongWord; Steps: QWord);
procedure APCWriteDMA1ConfigWords(Stream, LowSteps, HighSteps: LongWord);
procedure APCDMA1SetDirectMode(Stream: LongWord);
procedure APCDMA1BindTimer3Peripheral(Stream, Address: LongWord);

implementation

const
  DisablePollLimit = 256;
  ConfigWritableBits = $0E007DC8; { HTIE, DIR, CIRC, MINC, PSIZE/MSIZE and CHSEL. }

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

procedure CompleteClockEnable; assembler; nostackframe;
asm
  dsb
end;

procedure WriteBit(Address, BitIndex, Value: LongWord);
begin
  StoreRegister($42000000 + (Address-$40000000)*32 + 4*BitIndex, Value);
end;

procedure CheckStreamIndex(Stream: LongWord); inline;
begin
  case Stream of
    2, 4, 5, 7: ;
  else
    Halt(215);
  end;
end;

function ControlAddress(Stream: LongWord): LongWord;
begin
  CheckStreamIndex(Stream);
  Result := PtrUInt(@APCDMA1Streams[Stream].CR);
end;

function DisabledControlAddress(Stream: LongWord): LongWord;
begin
  Result := ControlAddress(Stream);
  if LoadRegister(Result) and 1 <> 0 then Halt(215);
end;

procedure APCEnableDMA1Clock;
begin
  WriteBit($40023830, 21, 1);
  CompleteClockEnable;
end;

{$push}
{$optimization nocse}
procedure APCStopDMA1StreamAt(Address: LongWord);
var Attempt: LongWord;
begin
  if PLongWord(Address)^ and 1 = 0 then Exit;
  { The shift drops the peripheral base from the bit-band offset. }
  PLongWord($42000000 + (Address shl 5))^ := 0;
  Attempt := DisablePollLimit;
  repeat
    if PLongWord(Address)^ and 1 = 0 then Exit;
    Dec(Attempt);
  until Attempt = 0;
  Halt(215);
end;
{$pop}

procedure APCStopDMA1Stream(Stream: LongWord);
begin
  APCStopDMA1StreamAt(ControlAddress(Stream));
end;

function APCReadDMA1StreamEnable(Stream: LongWord): LongWord;
begin
  Result := LoadRegister(ControlAddress(Stream)) and 1;
end;

procedure APCZeroDMA1Stream(Stream: LongWord);
var Address: LongWord;
begin
  Address := ControlAddress(Stream);
  APCStopDMA1StreamAt(Address);
  StoreRegister(Address, 0);
end;

procedure CheckConfigBit(BitIndex: LongWord); inline;
begin
  if (BitIndex > 31) or (ConfigWritableBits and (LongWord(1) shl BitIndex) = 0) then Halt(215);
end;

procedure APCWriteDMA1ConfigBit(Stream, BitIndex, Value: LongWord);
begin
  if Value > 1 then Halt(215);
  CheckConfigBit(BitIndex);
  WriteBit(DisabledControlAddress(Stream), BitIndex, Value);
end;

procedure APCWriteDMA1ConfigBits(Stream: LongWord; Steps: QWord);
begin
  APCWriteDMA1ConfigWords(Stream, LongWord(Steps), LongWord(Steps shr 32));
end;

procedure APCWriteDMA1ConfigWords(Stream, LowSteps, HighSteps: LongWord);
var AliasBase, Step, BitIndex: LongWord;
begin
  if (LowSteps or HighSteps) = 0 then Exit;
  CheckStreamIndex(Stream);
  AliasBase := Stream * APCDMA1AliasStride;
  { Each six-bit step holds a bit position and a value; consume in source order. }
  repeat
    Step := LowSteps and $3F;
    BitIndex := Step and $1F;
    if ConfigWritableBits and (LongWord(1) shl BitIndex) = 0 then Halt(215);
    if APCDMA1Streams[Stream].CR and 1 <> 0 then Halt(215);
    APCDMA1BitAliases[AliasBase+BitIndex] := Step shr 5;
    LowSteps := (LowSteps shr 6) or (HighSteps shl 26);
    HighSteps := HighSteps shr 6;
  until (LowSteps or HighSteps) = 0;
end;

procedure APCDMA1SetDirectMode(Stream: LongWord);
begin
  StoreRegister(DisabledControlAddress(Stream)+$14, 0);
end;

procedure APCDMA1BindTimer3Peripheral(Stream, Address: LongWord);
var Expected: LongWord;
begin
  case Stream of
    4: Expected := $40000434;
    5: Expected := $40000438;
    7: Expected := $4000043C;
    2: Expected := $40000440;
  else
    Halt(215);
  end;
  if Address <> Expected then Halt(215);
  StoreRegister(DisabledControlAddress(Stream)+$08, Address);
end;

end.
