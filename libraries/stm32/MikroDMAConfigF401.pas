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

const
  WritableConfigBits = $0E030450; { TCIE, DIR0, MINC, PL and CHSEL. }
  ClearOnlyConfigBits = $01E07AA0; { PFCTRL, DIR1, PINC, PSIZE/MSIZE and burst mode. }
  CircularModeBit = $100;
{$push}
{$J-}
  AllowedConfigBits: array[0..3] of LongWord = (
    WritableConfigBits or ClearOnlyConfigBits or CircularModeBit, WritableConfigBits or CircularModeBit,
    WritableConfigBits or ClearOnlyConfigBits, WritableConfigBits
  );
{$pop}

var
  DMA2ClockEnable: LongWord absolute $42470658;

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
  { The shift drops the peripheral base from the bit-band offset. }
  PLongWord($42000000 + (Address shl 5) + BitIndex * 4)^ := Value;
end;

function DisabledControlAddress(Stream: LongWord): LongWord;
begin
  Result := ControlAddress(Stream);
  if PLongWord(Result)^ and 1 <> 0 then Halt(208);
end;

procedure APCEnableDMA2Clock;
begin
  DMA2ClockEnable := 1;
  CompleteClockEnable;
end;

procedure APCZeroDMA2DisabledStream(Stream: LongWord);
begin
  PLongWord(DisabledControlAddress(Stream))^ := 0;
end;

function APCReadDMA2StreamEnable(Stream: LongWord): LongWord;
begin
  Result := PLongWord(ControlAddress(Stream))^ and 1;
end;

procedure APCRequestDMA2StreamDisable(Stream: LongWord);
begin
  WriteBit(ControlAddress(Stream), 0, 0);
end;

procedure APCWriteDMA2StreamConfigBit(Stream, BitIndex, Value: LongWord);
var Address: LongWord;
begin
  if (BitIndex > 31) or (Value > 1) then Halt(208);
  { Bit 1 of a validated stream number distinguishes Stream 7 from Stream 5. }
  if AllowedConfigBits[(Stream and 2) or Value] and (LongWord(1) shl BitIndex) = 0 then Halt(208);
  Address := ControlAddress(Stream);
  if PLongWord(Address)^ and 1 <> 0 then Halt(208);
  PLongWord($42000000 + (Address shl 5) + BitIndex * 4)^ := Value;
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
  PLongWord(DisabledControlAddress(Stream) + $08)^ := $40011004;
end;

end.
