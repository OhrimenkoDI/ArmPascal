unit MikroClockF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroClockF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCSetF401HseFrequency(Hz: LongWord);
procedure APCReadF401Clock(out AhbHz, Apb2Hz: LongWord);
function APCReadF401Apb1Clock: LongWord;

implementation

const
  RccCfg = $40023808;
  RccPll = $40023804;
  HsiHz = 16000000;
  AhbShift: array[0..15] of Byte = (0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9);
  ApbShift: array[0..7] of Byte = (0,0,0,0,1,2,3,4);

var ExternalHz: LongWord;

procedure APCSetF401HseFrequency(Hz: LongWord);
begin
  ExternalHz := Hz;
end;

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

function ReadAhbClock(out Config: LongWord): LongWord;
var Pll, M, N, P, PllInput, SysClock: LongWord;
    VcoNumerator: QWord;
begin
  Result := 0;
  Config := LoadRegister(RccCfg);
  case (Config shr 2) and 3 of { SWS: active source. }
    0: SysClock := HsiHz;
    1: begin
      SysClock := ExternalHz;
      if (SysClock < 1000000) or (SysClock > 50000000) then Exit;
    end;
    2: begin
      Pll := LoadRegister(RccPll);
      M := Pll and $3F;
      N := (Pll shr 6) and $1FF;
      P := 2 * (((Pll shr 16) and 3) + 1);
      if (M < 2) or (N < 192) or (N > 432) then Exit;
      PllInput := HsiHz;
      if Pll and $00400000 <> 0 then begin
        PllInput := ExternalHz;
        if PllInput > 50000000 then Exit;
      end;
      if (PllInput < 1000000 * M) or (PllInput > 2000000 * M) then Exit;
      VcoNumerator := QWord(PllInput) * N;
      if (VcoNumerator < QWord(192000000) * M) or (VcoNumerator > QWord(432000000) * M) or
         (VcoNumerator > QWord(84000000) * M * P) then Exit;
      SysClock := VcoNumerator div (M * P);
    end;
  else
    Exit;
  end;
  Result := SysClock shr AhbShift[(Config shr 4) and $F];
end;

procedure APCReadF401Clock(out AhbHz, Apb2Hz: LongWord);
var Config: LongWord;
begin
  AhbHz := ReadAhbClock(Config);
  Apb2Hz := AhbHz shr ApbShift[(Config shr 13) and 7];
end;

function APCReadF401Apb1Clock: LongWord;
var AhbHz, Config: LongWord;
begin
  AhbHz := ReadAhbClock(Config);
  Result := AhbHz shr ApbShift[(Config shr 10) and 7];
end;

end.
