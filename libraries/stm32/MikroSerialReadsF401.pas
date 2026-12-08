unit MikroSerialReadsF401;
{$mode objfpc}{$H-}
{$if not (defined(FPC_MCU_STM32F401CC) or defined(FPC_MCU_STM32F401RC) or defined(FPC_MCU_STM32F401RE))}
  {$fatal MikroSerialReadsF401 requires an STM32F401CC/RC/RE target}
{$endif}

interface

function APCReadUSART1Status: LongWord;
function APCReadUSART1Data: LongWord;
function APCReadDMA2Stream5Count: LongWord;

implementation

{ Keep the load out of line. Each call performs one full-width device read,
  including the read side effects when the caller discards the value. }
function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

function APCReadUSART1Status: LongWord;
begin
  Result := LoadRegister($40011000);
end;

function APCReadUSART1Data: LongWord;
begin
  Result := LoadRegister($40011004);
end;

function APCReadDMA2Stream5Count: LongWord;
begin
  Result := LoadRegister($4002648C);
end;

end.
