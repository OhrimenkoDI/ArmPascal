unit MikroBitOpsF767;
{$mode objfpc}{$H-}{$R-}{$Q-}
interface
{$if not (defined(FPC_MCU_STM32F767ZI) or defined(FPC_MCU_STM32H743VI))}
{$fatal The bit operations library requires STM32F767ZI or STM32H743VI}
{$endif}

procedure SetBit(var Value: LongWord; BitIndex: LongWord);
procedure ClearBit(var Value: LongWord; BitIndex: LongWord);

function TestBit(Value, BitIndex: LongWord): Boolean;

implementation

procedure SetBit(var Value: LongWord; BitIndex: LongWord); assembler; nostackframe;
asm
  cmp r1, #31
  bhi .LSetBitDone
  movs r2, #1
  lsls r2, r2, r1
  ldr r3, [r0]
  orrs r3, r3, r2
  str r3, [r0]
.LSetBitDone:
end;

procedure ClearBit(var Value: LongWord; BitIndex: LongWord); assembler; nostackframe;
asm
  cmp r1, #31
  bhi .LClearBitDone
  movs r2, #1
  lsls r2, r2, r1
  ldr r3, [r0]
  bics r3, r3, r2
  str r3, [r0]
.LClearBitDone:
end;

function TestBit(Value, BitIndex: LongWord): Boolean; assembler; nostackframe;
asm
  cmp r1, #31
  bhi .LTestBitFalse
  lsrs r0, r0, r1
  ands r0, r0, #1
  b .LTestBitDone
.LTestBitFalse:
  movs r0, #0
.LTestBitDone:
end;

end.
