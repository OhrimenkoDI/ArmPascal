{ SPI NOR on MiniSTM32H743/H750: SPI1 PB3/PB4/PD7, active-low CS on PD6. }
unit w25qxx_spi1;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

const
  W25Q_SPI_SectorSize = 4096;

{ SPI1 uses PLL1Q. Its clock must be enabled and at most 120 MHz. }
function W25Q_SPI_Init: HAL_StatusTypeDef;
function W25Q_SPI_Capacity: LongWord;
function W25Q_SPI_Read(Data: PByte; Address, Count: LongWord): HAL_StatusTypeDef;
function W25Q_SPI_EraseSector(Address: LongWord): HAL_StatusTypeDef;
function W25Q_SPI_WriteNoCheck(Data: PByte; Address, Count: LongWord): HAL_StatusTypeDef;

implementation

uses stm32h743xx, stm32h7xx_hal, stm32h7xx_hal_gpio, stm32h7xx_hal_rcc, stm32h7xx_hal_spi;

const
  RCC_APB2ENR = RCC_BASE + $F0;
  RCC_APB2RSTR = RCC_BASE + $98;
  SPI1_Clock = 1 shl 12;
  ChipSelect = 1 shl 6;
  MosiPin = 1 shl 7;
  ClockAndMisoPins = (1 shl 3) or (1 shl 4);
  SPI1_CR1 = $40013000;
  SPI1_CR2 = SPI1_CR1 + $04;
  SPI1_CFG1 = SPI1_CR1 + $08;
  SPI1_CFG2 = SPI1_CR1 + $0C;
  SPI1_SR = SPI1_CR1 + $14;
  SPI1_IFCR = SPI1_CR1 + $18;
  SPI1_TXDR = SPI1_CR1 + $20;
  SPI1_RXDR = SPI1_CR1 + $30;
  SPI_Enable = 1;
  SPI_Start = 1 shl 9;
  SPI_SSI = 1 shl 12;
  SPI_RxPending = 1;
  SPI_TxReady = 1 shl 1;
  SPI_End = 1 shl 3;
  SPI_Faults = (1 shl 6) or (1 shl 8) or (1 shl 9);
  SPI_Clear = SPI_Faults or SPI_End or (1 shl 4);
  SPI_TransferTimeout = 100;
  NOR_WriteEnable = $06;
  NOR_Status = $05;
  NOR_Read = $03;
  NOR_Program = $02;
  NOR_Erase4K = $20;
  NOR_ResetEnable = $66;
  NOR_Reset = $99;
  NOR_JedecID = $9F;
  NOR_Busy = 1;
  NOR_WriteLatch = 2;
  NOR_PageSize = 256;

var
  Capacity: LongWord;

procedure ConfigureSPI;
begin
  WRITE_REG(SPI1_CR1, SPI_SSI);
  WRITE_REG(SPI1_CFG1, (1 shl 28) or 7); { PLL1Q / 4, 8 bit, 1-frame threshold. }
  WRITE_REG(SPI1_CFG2, (1 shl 31) or (1 shl 26) or (1 shl 22)); { Mode 0, software NSS. }
end;

procedure ResetSPI;
begin
  MODIFY_REG(RCC_APB2RSTR, 0, SPI1_Clock);
  READ_REG(RCC_APB2RSTR);
  MODIFY_REG(RCC_APB2RSTR, SPI1_Clock, 0);
  ConfigureSPI;
end;

function WaitSPI(Flag, Started: LongWord): HAL_StatusTypeDef;
var
  Status: LongWord;
begin
  repeat
    Status := READ_REG(SPI1_SR);
    if (Status and SPI_Faults) <> 0 then Exit(HAL_ERROR);
    if (Status and Flag) <> 0 then Exit(HAL_OK);
  until LongWord(HAL_GetTick - Started) >= SPI_TransferTimeout;
  Result := HAL_TIMEOUT;
end;

function Command(OpCode: Byte; HasAddress: Boolean; Address: LongWord;
  Source, Destination: PByte; Size: Word): HAL_StatusTypeDef;
var
  Index, Header, Frames: Word;
  Tx, Rx: Byte;
  Started: LongWord;
begin
  Header := 1;
  if HasAddress then Header := 4;
  Frames := Header + Size;
  WRITE_REG(SPI1_IFCR, SPI_Clear);
  WRITE_REG(SPI1_CR2, Frames);
  WRITE_REG(SPI1_CR1, SPI_SSI or SPI_Enable);
  HAL_GPIO_WritePin(GPIOD, ChipSelect, GPIO_PIN_RESET);
  WRITE_REG(SPI1_CR1, SPI_SSI or SPI_Enable or SPI_Start);
  Started := HAL_GetTick;
  Result := HAL_OK;
  for Index := 0 to Frames - 1 do
  begin
    Tx := $FF;
    if Index = 0 then Tx := OpCode
    else if Index < Header then Tx := Byte(Address shr (8*(3-Index)))
    else if Source <> nil then Tx := Source[Index-Header];
    Result := WaitSPI(SPI_TxReady, Started);
    if Result <> HAL_OK then Break;
    SPI_WriteByte(SPI1_TXDR, Tx);
    Result := WaitSPI(SPI_RxPending, Started);
    if Result <> HAL_OK then Break;
    Rx := SPI_ReadByte(SPI1_RXDR);
    if (Index >= Header) and (Destination <> nil) then Destination[Index-Header] := Rx;
  end;
  if Result = HAL_OK then Result := WaitSPI(SPI_End, Started);
  if Result = HAL_OK then
  begin
    WRITE_REG(SPI1_IFCR, SPI_Clear);
    WRITE_REG(SPI1_CR1, SPI_SSI);
  end;
  HAL_GPIO_WritePin(GPIOD, ChipSelect, GPIO_PIN_SET);
  if Result <> HAL_OK then ResetSPI;
end;

function WaitReady(Timeout: LongWord): HAL_StatusTypeDef;
var
  Started: LongWord;
  Status: Byte;
begin
  Started := HAL_GetTick;
  repeat
    Result := Command(NOR_Status, False, 0, nil, @Status, 1);
    if (Result <> HAL_OK) or ((Status and NOR_Busy) = 0) then Exit;
  until LongWord(HAL_GetTick - Started) >= Timeout;
  Result := HAL_TIMEOUT;
end;

function WriteEnable: HAL_StatusTypeDef;
var
  Status: Byte;
begin
  Result := WaitReady(500);
  if Result = HAL_OK then Result := Command(NOR_WriteEnable, False, 0, nil, nil, 0);
  if Result = HAL_OK then Result := Command(NOR_Status, False, 0, nil, @Status, 1);
  if (Result = HAL_OK) and ((Status and NOR_WriteLatch) = 0) then Result := HAL_ERROR;
end;

function W25Q_SPI_Init: HAL_StatusTypeDef;
var
  Pins: GPIO_InitTypeDef;
  JEDEC: array[0..2] of Byte;
begin
  Capacity := 0;
  __HAL_RCC_GPIOB_CLK_ENABLE;
  __HAL_RCC_GPIOD_CLK_ENABLE;
  HAL_GPIO_WritePin(GPIOD, ChipSelect, GPIO_PIN_SET);
  Pins := Default(GPIO_InitTypeDef);
  Pins.Speed := GPIO_SPEED_FREQ_VERY_HIGH;
  Pins.Pin := ChipSelect;
  Pins.Mode := GPIO_MODE_OUTPUT_PP;
  HAL_GPIO_Init(GPIOD, @Pins);
  Pins.Mode := GPIO_MODE_AF_PP;
  Pins.Alternate := 5;
  Pins.Pin := MosiPin;
  HAL_GPIO_Init(GPIOD, @Pins);
  Pins.Pin := ClockAndMisoPins;
  HAL_GPIO_Init(GPIOB, @Pins);
  MODIFY_REG(RCC_D2CCIP1R, 7 shl 12, 0); { PLL1Q kernel clock. }
  MODIFY_REG(RCC_APB2ENR, 0, SPI1_Clock);
  READ_REG(RCC_APB2ENR);
  ResetSPI;
  HAL_Delay(5);
  Result := Command(NOR_ResetEnable, False, 0, nil, nil, 0);
  if Result = HAL_OK then Result := Command(NOR_Reset, False, 0, nil, nil, 0);
  if Result <> HAL_OK then Exit;
  HAL_Delay(1);
  Result := Command(NOR_JedecID, False, 0, nil, @JEDEC[0], SizeOf(JEDEC));
  if Result <> HAL_OK then Exit;
  if (JEDEC[0] <> $EF) or ((JEDEC[1] <> $40) and (JEDEC[1] <> $60)) or
    (JEDEC[2] < $14) or (JEDEC[2] > $18) then Exit(HAL_ERROR);
  Capacity := LongWord(1) shl JEDEC[2];
end;

function W25Q_SPI_Capacity: LongWord;
begin
  Result := Capacity;
end;

function ValidRange(Address, Count: LongWord): Boolean;
begin
  Result := (Address < Capacity) and (Count > 0) and (Count <= Capacity - Address);
end;

function W25Q_SPI_Read(Data: PByte; Address, Count: LongWord): HAL_StatusTypeDef;
var
  Chunk: Word;
begin
  if (Data = nil) or not ValidRange(Address, Count) then Exit(HAL_ERROR);
  Result := WaitReady(500);
  while (Result = HAL_OK) and (Count <> 0) do
  begin
    if Count > W25Q_SPI_SectorSize then Chunk := W25Q_SPI_SectorSize else Chunk := Word(Count);
    Result := Command(NOR_Read, True, Address, nil, Data, Chunk);
    Inc(Address, Chunk);
    Inc(Data, Chunk);
    Dec(Count, Chunk);
  end;
end;

function W25Q_SPI_EraseSector(Address: LongWord): HAL_StatusTypeDef;
begin
  if not ValidRange(Address, W25Q_SPI_SectorSize) or
    ((Address and (W25Q_SPI_SectorSize - 1)) <> 0) then Exit(HAL_ERROR);
  Result := WriteEnable;
  if Result = HAL_OK then Result := Command(NOR_Erase4K, True, Address, nil, nil, 0);
  if Result = HAL_OK then Result := WaitReady(500);
end;

function W25Q_SPI_WriteNoCheck(Data: PByte; Address, Count: LongWord): HAL_StatusTypeDef;
var
  Chunk: Word;
begin
  if (Data = nil) or not ValidRange(Address, Count) then Exit(HAL_ERROR);
  Result := HAL_OK;
  while (Result = HAL_OK) and (Count <> 0) do
  begin
    Chunk := NOR_PageSize - (Address and (NOR_PageSize - 1));
    if Count < Chunk then Chunk := Word(Count);
    Result := WriteEnable;
    if Result = HAL_OK then Result := Command(NOR_Program, True, Address, Data, nil, Chunk);
    if Result = HAL_OK then Result := WaitReady(20);
    Inc(Address, Chunk);
    Inc(Data, Chunk);
    Dec(Count, Chunk);
  end;
end;

end.
