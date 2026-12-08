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

var
  { Numeric absolute references preserve volatile accesses in the pinned compiler. }
  APCDMA1Streams: array[0..7] of TDMA1StreamRegisters absolute $40026010;

procedure APCEnableDMA1Clock;
procedure APCZeroDMA1Stream(Stream: LongWord);
procedure APCStopDMA1Stream(Stream: LongWord);
procedure APCStopDMA1StreamAt(Address: LongWord);
function APCReadDMA1StreamEnable(Stream: LongWord): LongWord;
procedure APCWriteDMA1ConfigBit(Stream, BitIndex, Value: LongWord);
procedure APCWriteDMA1ConfigBits(Stream: LongWord; Steps: QWord);
procedure APCDMA1SetDirectMode(Stream: LongWord);
procedure APCDMA1BindTimer3Peripheral(Stream, Address: LongWord);

implementation

const
  DisablePollLimit = 256;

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

function ControlAddress(Stream: LongWord): LongWord;
begin
  case Stream of
    2, 4, 5, 7: Result := PtrUInt(@APCDMA1Streams[Stream].CR);
  else
    Halt(215);
  end;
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

procedure APCStopDMA1StreamAt(Address: LongWord);
var Attempt: LongWord;
begin
  if LoadRegister(Address) and 1 = 0 then Exit;
  WriteBit(Address, 0, 0);
  for Attempt := 1 to DisablePollLimit do
    if LoadRegister(Address) and 1 = 0 then Exit;
  Halt(215);
end;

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

procedure APCWriteDMA1ConfigBit(Stream, BitIndex, Value: LongWord);
begin
  if Value > 1 then Halt(215);
  case BitIndex of
    3, 6..8, 10..14, 25..27: ;
  else
    Halt(215);
  end;
  WriteBit(DisabledControlAddress(Stream), BitIndex, Value);
end;

procedure APCWriteDMA1ConfigBits(Stream: LongWord; Steps: QWord);
var Step: LongWord;
begin
  { Low bits encode the next bit position and value. Zero ends the sequence. }
  while Steps <> 0 do begin
    Step := LongWord(Steps) and $3F;
    APCWriteDMA1ConfigBit(Stream, Step and $1F, Step shr 5);
    Steps := Steps shr 6;
  end;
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
