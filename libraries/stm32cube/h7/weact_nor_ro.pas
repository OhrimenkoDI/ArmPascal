{ WeAct SPI1 and QUADSPI read-only transport. No chip reset, WREN, QE change
  or QPI transition. Start from normal single-line mode, not a live XIP bus.
  Requires HAL timebase, SPI123 from PLL1Q=48 MHz, QSPI from HCLK=64 MHz. }
unit weact_nor_ro;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

const
  NOR_SPI = 0;
  NOR_QSPI = 1;
  NOR_BlockBytes = 4096;

type
  TNorBlock = array[0..NOR_BlockBytes-1] of Byte;

function NorOpen(Lun: Byte): HAL_StatusTypeDef;
function NorId(Lun: Byte): LongWord;
function NorBlocks(Lun: Byte): LongWord;
function NorRead(Lun: Byte; LBA: LongWord; var Data: TNorBlock): HAL_StatusTypeDef;

implementation

uses stm32h743xx, stm32h7xx_hal, stm32h7xx_hal_gpio, stm32h7xx_hal_rcc,
  stm32h7xx_hal_spi, stm32h7xx_hal_qspi, quadspi;

const
  SPI = $40013000;
  SelectPin = 1 shl 6;
  Faults = (1 shl 6) or (1 shl 8) or (1 shl 9);
  ClearFlags = Faults or 8 or 16;
  Timeout = 150;
  ReadId = $9F;
  ReadStatus = $05;
  ReadBytes = $03;

var
  Jedec, Blocks: array[0..1] of LongWord;

procedure ResetController;
begin
  MODIFY_REG(RCC_BASE+$98, 0, 1 shl 12);
  READ_REG(RCC_BASE+$98);
  MODIFY_REG(RCC_BASE+$98, 1 shl 12, 0);
  WRITE_REG(SPI, 1 shl 12);
  WRITE_REG(SPI+8, (1 shl 28) or 7);
  WRITE_REG(SPI+12, (LongWord(1) shl 31) or (1 shl 26) or (1 shl 22));
end;

procedure InitSPI;
var Pins: GPIO_InitTypeDef;
begin
  __HAL_RCC_GPIOB_CLK_ENABLE;
  __HAL_RCC_GPIOD_CLK_ENABLE;
  HAL_GPIO_WritePin(GPIOD, SelectPin, GPIO_PIN_SET);
  Pins := Default(GPIO_InitTypeDef);
  Pins.Speed := GPIO_SPEED_FREQ_VERY_HIGH;
  Pins.Pin := SelectPin;
  Pins.Mode := GPIO_MODE_OUTPUT_PP;
  HAL_GPIO_Init(GPIOD, @Pins);
  Pins.Mode := GPIO_MODE_AF_PP;
  Pins.Alternate := 5;
  Pins.Pin := 1 shl 7;
  HAL_GPIO_Init(GPIOD, @Pins);
  Pins.Pin := (1 shl 3) or (1 shl 4);
  HAL_GPIO_Init(GPIOB, @Pins);
  MODIFY_REG(RCC_D2CCIP1R, 7 shl 12, 0);
  MODIFY_REG(RCC_BASE+$F0, 0, 1 shl 12);
  READ_REG(RCC_BASE+$F0);
  ResetController;
end;

function WaitSPI(Bit, Started: LongWord): HAL_StatusTypeDef;
var Status: LongWord;
begin
  repeat
    Status := READ_REG(SPI+$14);
    if Status and Faults <> 0 then Exit(HAL_ERROR);
    if Status and Bit <> 0 then Exit(HAL_OK);
  until LongWord(HAL_GetTick-Started) >= Timeout;
  Result := HAL_TIMEOUT;
end;

{ Data phase of 03h only. Keep at most four dummy bytes in flight so that
  even a long interrupt cannot overfill the RX FIFO. DSIZE=8, FTHLV=1. }
function ReadPayload(Dest: PByte; Count, Started: LongWord): HAL_StatusTypeDef;
const
  Window = 4;
var
  Sent, Received, Status: LongWord;
begin
  Sent := 0;
  Received := 0;
  while Received < Count do
  begin
    Status := READ_REG(SPI+$14);
    if Status and Faults <> 0 then Exit(HAL_ERROR);
    if (Status and 1) <> 0 then
    begin
      if Received = Sent then Exit(HAL_ERROR);
      Dest[Received] := SPI_ReadByte(SPI+$30);
      Inc(Received);
    end;
    if ((Status and 2) <> 0) and (Sent < Count) and (LongWord(Sent-Received) < Window) then
    begin
      SPI_WriteByte(SPI+$20,$FF);
      Inc(Sent);
    end
    else if (Status and 1) = 0 then
      if LongWord(HAL_GetTick-Started) >= Timeout then Exit(HAL_TIMEOUT);
  end;
  Result := HAL_OK;
end;

function ReceiveSPI(Op: Byte; Addr: LongWord; Dest: PByte; Count: Word): HAL_StatusTypeDef;
var
  I, Header, Frames, SerialFrames: Word;
  V: Byte;
  T: LongWord;
begin
  if Op = ReadBytes then Header := 4 else Header := 1;
  Frames := Count+Header;
  WRITE_REG(SPI+$18, ClearFlags);
  WRITE_REG(SPI+4, Frames);
  WRITE_REG(SPI, $1001);
  HAL_GPIO_WritePin(GPIOD, SelectPin, GPIO_PIN_RESET);
  WRITE_REG(SPI, $1201);
  T := HAL_GetTick;
  if Op = ReadBytes then SerialFrames := Header else SerialFrames := Frames;
  for I := 0 to SerialFrames-1 do
  begin
    V := $FF;
    if I = 0 then V := Op
    else if I < Header then V := Byte(Addr shr (8*(3-I)));
    Result := WaitSPI(2,T);
    if Result <> HAL_OK then Break;
    SPI_WriteByte(SPI+$20,V);
    Result := WaitSPI(1,T);
    if Result <> HAL_OK then Break;
    V := SPI_ReadByte(SPI+$30);
    if I >= Header then Dest[I-Header] := V;
  end;
  if (Result = HAL_OK) and (Op = ReadBytes) then Result := ReadPayload(Dest,Count,T);
  if Result = HAL_OK then Result := WaitSPI(8,T);
  HAL_GPIO_WritePin(GPIOD, SelectPin, GPIO_PIN_SET);
  if Result = HAL_OK then
  begin
    WRITE_REG(SPI+$18, ClearFlags);
    WRITE_REG(SPI, $1000);
  end
  else ResetController;
end;

{ The aligned 03h block path is the sole consumer of this FIFO. Read four
  words only after SR.FLEVEL reports at least 16 received bytes. }
function ReadQspiBlock(Dest: PLongWord): HAL_StatusTypeDef;
const
  QSR = stm32h7xx_hal_qspi.QUADSPI + $08;
  QFCR = stm32h7xx_hal_qspi.QUADSPI + $0C;
  QDLR = stm32h7xx_hal_qspi.QUADSPI + $10;
  QCCR = stm32h7xx_hal_qspi.QUADSPI + $14;
  QAR = stm32h7xx_hal_qspi.QUADSPI + $18;
  QDR = stm32h7xx_hal_qspi.QUADSPI + $20;
  TransferError = 1;
  Complete = 2;
  LevelMask = $3F00;
var
  Started, Address, Remaining, Status: LongWord;
begin
  Result := HAL_ERROR;
  if not hqspi.DataPending then Exit;
  hqspi.DataPending := False;
  if READ_REG(QDLR) <> NOR_BlockBytes-1 then Exit;
  Started := HAL_GetTick;
  Address := READ_REG(QAR);
  MODIFY_REG(QCCR, 3 shl 26, 1 shl 26);
  WRITE_REG(QAR, Address);
  Remaining := NOR_BlockBytes;
  while True do
  begin
    Status := READ_REG(QSR);
    if (Status and TransferError) <> 0 then Exit;
    if Remaining = 0 then
    begin
      if (Status and LevelMask) <> 0 then Exit;
      if (Status and Complete) <> 0 then
      begin
        WRITE_REG(QFCR, Complete);
        Exit(HAL_OK);
      end;
    end
    else if (Status and LevelMask) >= (16 shl 8) then
    begin
      Dest[0] := READ_REG(QDR);
      Dest[1] := READ_REG(QDR);
      Dest[2] := READ_REG(QDR);
      Dest[3] := READ_REG(QDR);
      Inc(Dest,4);
      Dec(Remaining,16);
      Continue;
    end
    else if (Status and Complete) <> 0 then Exit;
    if LongWord(HAL_GetTick-Started) >= Timeout then Exit(HAL_TIMEOUT);
  end;
end;

function Receive(Lun, Op: Byte; Addr: LongWord; Dest: PByte; Count: Word): HAL_StatusTypeDef;
var Cmd: QSPI_CommandTypeDef;
begin
  if not (Op in [ReadId, ReadStatus, ReadBytes]) then Exit(HAL_ERROR);
  if Lun = NOR_SPI then Exit(ReceiveSPI(Op,Addr,Dest,Count));
  Cmd := Default(QSPI_CommandTypeDef);
  Cmd.Instruction := Op;
  Cmd.InstructionMode := QSPI_INSTRUCTION_1_LINE;
  Cmd.DataMode := QSPI_DATA_1_LINE;
  Cmd.NbData := Count;
  if Op = ReadBytes then
  begin
    Cmd.AddressMode := QSPI_ADDRESS_1_LINE;
    Cmd.AddressSize := QSPI_ADDRESS_24_BITS;
    Cmd.Address := Addr;
  end;
  Result := HAL_QSPI_Command(@hqspi,@Cmd,Timeout);
  if Result <> HAL_OK then Exit;
  if (Op = ReadBytes) and (Count = NOR_BlockBytes) and ((PtrUInt(Dest) and 3) = 0) then
    Result := ReadQspiBlock(PLongWord(Dest))
  else
    Result := HAL_QSPI_Receive(@hqspi,Dest,Timeout);
  if Result <> HAL_OK then HAL_QSPI_Abort(@hqspi);
end;

function CheckReady(Lun: Byte): HAL_StatusTypeDef;
var V: Byte;
begin
  Result := Receive(Lun,ReadStatus,0,@V,1);
  if (Result = HAL_OK) and ((V and 3) <> 0) then Result := HAL_BUSY;
end;

function NorOpen(Lun: Byte): HAL_StatusTypeDef;
var Id: array[0..2] of Byte;
begin
  if Lun > 1 then Exit(HAL_ERROR);
  Jedec[Lun] := 0;
  Blocks[Lun] := 0;
  if Lun = NOR_SPI then InitSPI
  else
  begin
    Result := MX_QUADSPI_Init;
    if Result <> HAL_OK then Exit;
  end;
  HAL_Delay(5);
  Result := Receive(Lun,ReadId,0,@Id[0],3);
  if Result <> HAL_OK then Exit;
  Jedec[Lun] := (LongWord(Id[0]) shl 16) or (LongWord(Id[1]) shl 8) or Id[2];
  { Puya 85 20 17 is present on both buses of the H743 test board. }
  if Jedec[Lun] <> $852017 then
    if (Id[0] <> $EF) or not (Id[1] in [$40,$60]) or
       (Id[2] < $14) or (Id[2] > $18) then Exit(HAL_ERROR);
  Result := CheckReady(Lun);
  if Result <> HAL_OK then Exit;
  if Lun = NOR_QSPI then
  begin
    hqspi.Init.FlashSize := Id[2]-1;
    Result := HAL_QSPI_Init(@hqspi);
    if Result <> HAL_OK then Exit;
  end;
  Blocks[Lun] := (LongWord(1) shl Id[2]) div NOR_BlockBytes;
end;

function NorId(Lun: Byte): LongWord;
begin
  if Lun > 1 then Exit(0);
  Result := Jedec[Lun];
end;

function NorBlocks(Lun: Byte): LongWord;
begin
  if Lun > 1 then Exit(0);
  Result := Blocks[Lun];
end;

function NorRead(Lun: Byte; LBA: LongWord; var Data: TNorBlock): HAL_StatusTypeDef;
begin
  if LBA >= NorBlocks(Lun) then Exit(HAL_ERROR);
  Result := CheckReady(Lun);
  if Result = HAL_OK then
    Result := Receive(Lun,ReadBytes,LBA*NOR_BlockBytes,@Data[0],NOR_BlockBytes);
  if Result <> HAL_OK then Blocks[Lun] := 0;
end;

end.
