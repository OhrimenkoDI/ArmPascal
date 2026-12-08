unit MikroClockF401;
{$mode objfpc}{$H-}{$B-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroClockF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

procedure APCReadF401Clock(out AhbHz, Apb2Hz: LongWord);

implementation

const
  RccCfg = $40023808;
  RccPll = $40023804;
  HsiHz = 16000000;
  AhbShift: array[0..15] of Byte = (0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9);
  ApbShift: array[0..7] of Byte = (0,0,0,0,1,2,3,4);

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure APCReadF401Clock(out AhbHz, Apb2Hz: LongWord);
var Config, Pll, M, N, P, SysClock: LongWord;
    VcoNumerator: QWord;
begin
  AhbHz := 0;
  Apb2Hz := 0;
  Config := LoadRegister(RccCfg);
  case (Config shr 2) and 3 of { SWS: active source. }
    0: SysClock := HsiHz;
    2: begin
      Pll := LoadRegister(RccPll);
      M := Pll and $3F;
      N := (Pll shr 6) and $1FF;
      P := 2 * (((Pll shr 16) and 3)+1);
      if (Pll and $00400000 <> 0) or (M < 8) or (M > 16) or (N < 50) or (N > 432) then Exit;
      VcoNumerator := QWord(HsiHz) * N;
      if (VcoNumerator < QWord(100000000) * M) or (VcoNumerator > QWord(432000000) * M) then Exit;
      SysClock := VcoNumerator div (M * P);
      if SysClock > 84000000 then Exit;
    end;
  else
    Exit;
  end;
  AhbHz := SysClock shr AhbShift[(Config shr 4) and $F];
  Apb2Hz := AhbHz shr ApbShift[(Config shr 13) and 7];
end;

end.
