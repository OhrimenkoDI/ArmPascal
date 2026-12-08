unit MikroDMAConfigF401;
{$mode objfpc}{$H-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroDMAConfigF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

var
  { Numeric absolute references are volatile in the pinned ARM compiler. }
  APCDMA2S5Control: LongWord absolute $40026488;
  APCDMA2S7Control: LongWord absolute $400264B8;

{ The caller owns the stream throughout disable, poll and configuration. }
procedure APCEnableDMA2Clock;
procedure APCZeroDMA2DisabledStream(Stream: LongWord);
function APCReadDMA2StreamEnable(Stream: LongWord): LongWord;
procedure APCRequestDMA2StreamDisable(Stream: LongWord);
procedure APCWriteDMA2StreamConfigBit(Stream, BitIndex, Value: LongWord);
procedure APCWriteDMA2StreamConfigBits(Steps, More: LongWord);
procedure APCSetDMA2StreamDirectMode(Stream: LongWord);
procedure APCBindDMA2USART1Peripheral(Stream: LongWord);

implementation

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

function ControlAddress(Stream: LongWord): LongWord;
begin
  case Stream of
    5: Result := PtrUInt(@APCDMA2S5Control);
    7: Result := PtrUInt(@APCDMA2S7Control);
  else
    Halt(208);
  end;
end;

procedure WriteBit(Address, BitIndex, Value: LongWord);
begin
  StoreRegister($42000000 + (Address - $40000000) * 32 + BitIndex * 4, Value);
end;

function DisabledControlAddress(Stream: LongWord): LongWord;
begin
  Result := ControlAddress(Stream);
  if LoadRegister(Result) and 1 <> 0 then Halt(208);
end;

procedure APCEnableDMA2Clock;
begin
  WriteBit($40023830, 22, 1);
  CompleteClockEnable;
end;

procedure APCZeroDMA2DisabledStream(Stream: LongWord);
begin
  StoreRegister(DisabledControlAddress(Stream), 0);
end;

function APCReadDMA2StreamEnable(Stream: LongWord): LongWord;
begin
  Result := LoadRegister(ControlAddress(Stream)) and 1;
end;

procedure APCRequestDMA2StreamDisable(Stream: LongWord);
begin
  WriteBit(ControlAddress(Stream), 0, 0);
end;

procedure APCWriteDMA2StreamConfigBit(Stream, BitIndex, Value: LongWord);
begin
  if Value > 1 then Halt(208);
  case BitIndex of
    4, 6, 10, 16, 17, 25..27: ;
    8: if Stream <> 5 then Halt(208);
    5, 7, 9, 11..14, 21..24: if Value <> 0 then Halt(208);
  else
    Halt(208);
  end;
  WriteBit(DisabledControlAddress(Stream), BitIndex, Value);
end;

procedure APCWriteDMA2StreamConfigBits(Steps, More: LongWord);
var Step: LongWord;
begin
  { Each byte encodes the register bit, value, and stream selector.
    Consume writes in source order. The single-bit helper checks EN each time. }
  repeat
    while Steps <> 0 do begin
      Step := Steps and $FF;
      APCWriteDMA2StreamConfigBit(5 + ((Step shr 5) and 2), Step and 31, (Step shr 5) and 1);
      Steps := Steps shr 8;
    end;
    Steps := More;
    More := 0;
  until Steps = 0;
end;

procedure APCSetDMA2StreamDirectMode(Stream: LongWord);
begin
  WriteBit(DisabledControlAddress(Stream) + $14, 2, 0);
end;

procedure APCBindDMA2USART1Peripheral(Stream: LongWord);
begin
  StoreRegister(DisabledControlAddress(Stream) + $08, $40011004);
end;

end.
