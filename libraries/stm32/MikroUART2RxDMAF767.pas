unit MikroUART2RxDMAF767;
{$mode objfpc}{$H-}{$B-}
{$ifndef FPC_MCU_STM32F767ZI}
  {$fatal MikroUART2RxDMAF767 requires STM32F767ZI}
{$endif}

interface

procedure APCF767ProgramUART2Rx(Buffer: Pointer; ByteSize, Count: LongWord);
procedure APCF767StartUART2Rx(Buffer: Pointer; ByteSize, Count: LongWord);
function APCF767ReadUART2RxCount: LongWord;

implementation

const
{$if defined(APCF767UART2RxLinkedSRAM)}
  SramStart = $20020000;
  SramEnd = $20080000;
  BufferBytes = 130;
  TransferBytes = 128;
  CacheControl = $E000ED14;
  DataCacheEnabled = 1 shl 16;
{$elseif defined(APCGoZShuttleUART2RxDMALayout)}
  BufferAddress = $2000EBC8;
  BufferBytes = 252;
  TransferBytes = 250;
{$elseif defined(APCGoZG2TUART2RxDMALayout)}
  BufferAddress = $2000D5BF;
  BufferBytes = 130;
  TransferBytes = 128;
{$else}
  BufferAddress = $2000EC82;
  BufferBytes = 130;
  TransferBytes = 128;
{$endif}
  ClockRegister = $40023830;
{$if defined(APCF767UART2RxLinkedSRAM)}
  ClockMask = 1 shl 21; { DMA1 }
{$else}
  ClockMask = (1 shl 21) or (1 shl 20); { DMA1 and DTCM RAM }
{$endif}
  Control = $40026088;
  Remaining = $4002608C;
  Peripheral = $40026090;
  Destination = $40026094;
  Fifo = $4002609C;
  UART2Rdr = $40004424;
  ModeMask = (15 shl 25) or (15 shl 21) or (1 shl 18) or (15 shl 11) or
             (7 shl 8) or (7 shl 5) or 1;
  ExpectedMode = (4 shl 25) or (1 shl 10) or (1 shl 8);

function LoadRegister(Address: LongWord): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;

procedure StoreRegister(Address, Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;

function CheckStoppedConfig(Buffer: Pointer; ByteSize, Count: LongWord): LongWord;
begin
{$if defined(APCF767UART2RxLinkedSRAM)}
  if (ByteSize <> BufferBytes) or (Count <> TransferBytes) then Halt(216);
  if (PtrUInt(Buffer) < SramStart) or (PtrUInt(Buffer) > SramEnd - BufferBytes) then Halt(216);
  if (LoadRegister(CacheControl) and DataCacheEnabled) <> 0 then Halt(216);
{$else}
  if (PtrUInt(Buffer) <> BufferAddress) or (ByteSize <> BufferBytes) or
     (Count <> TransferBytes) then Halt(216);
{$endif}
  if (LoadRegister(ClockRegister) and ClockMask) <> ClockMask then Halt(216);
  Result := LoadRegister(Control);
  if ((Result and ModeMask) <> ExpectedMode) or (LoadRegister(Peripheral) <> UART2Rdr) or
     ((LoadRegister(Fifo) and 4) <> 0) then Halt(216);
end;

procedure APCF767ProgramUART2Rx(Buffer: Pointer; ByteSize, Count: LongWord);
begin
  CheckStoppedConfig(Buffer, ByteSize, Count);
  StoreRegister(Destination, PtrUInt(Buffer));
  StoreRegister(Remaining, Count);
end;

procedure APCF767StartUART2Rx(Buffer: Pointer; ByteSize, Count: LongWord);
var PreviousControl: LongWord;
begin
  PreviousControl := CheckStoppedConfig(Buffer, ByteSize, Count);
  if (LoadRegister(Destination) <> PtrUInt(Buffer)) or (APCF767ReadUART2RxCount <> Count) then Halt(216);
  asm
    dmb
  end;
  StoreRegister(Control, PreviousControl or 1);
end;

function APCF767ReadUART2RxCount: LongWord;
begin
  Result := LoadRegister(Remaining) and $FFFF;
end;

end.
