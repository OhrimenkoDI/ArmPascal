{ STM32H7 HAL SPI subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_spi;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

procedure SPI_WriteByte(Address: PtrUInt; Value: Byte); assembler; inline;
function SPI_ReadByte(Address: PtrUInt): Byte; assembler; inline;

type
  SPI_InitTypeDef = record
    Mode, Direction, DataSize, CLKPolarity, CLKPhase, NSS, BaudRatePrescaler,
    FirstBit, TIMode, CRCCalculation, CRCPolynomial, NSSPMode, NSSPolarity,
    FifoThreshold, TxCRCInitializationPattern, RxCRCInitializationPattern,
    MasterSSIdleness, MasterInterDataIdleness, MasterReceiverAutoSusp,
    MasterKeepIOState, IOSwap: LongWord;
  end;
  SPI_HandleTypeDef = record
    Instance: PtrUInt;
    Init: SPI_InitTypeDef;
    Lock, State, ErrorCode: LongWord;
  end;
  PSPI_HandleTypeDef = ^SPI_HandleTypeDef;
  SPI_MspInitProc = function(hspi: PSPI_HandleTypeDef): HAL_StatusTypeDef;
  SPI_MspDeInitProc = procedure(hspi: PSPI_HandleTypeDef);

const
  SPI4 = $40013400;
  SPI_MODE_MASTER = 1 shl 22;
  SPI_DIRECTION_1LINE = 3 shl 17;
  SPI_DATASIZE_8BIT = 7;
  SPI_POLARITY_LOW = 0;
  SPI_PHASE_1EDGE = 0;
  SPI_NSS_SOFT = 1 shl 26;
  SPI_BAUDRATEPRESCALER_8 = 2 shl 28;
  SPI_FIRSTBIT_MSB = 0;
  SPI_TIMODE_DISABLE = 0;
  SPI_CRCCALCULATION_DISABLE = 0;
  SPI_NSS_PULSE_ENABLE = 1 shl 30;
  SPI_NSS_POLARITY_LOW = 0;
  SPI_FIFO_THRESHOLD_01DATA = 0;
  SPI_CRC_INITIALIZATION_ALL_ZERO_PATTERN = 0;
  SPI_MASTER_SS_IDLENESS_00CYCLE = 0;
  SPI_MASTER_INTERDATA_IDLENESS_00CYCLE = 0;
  SPI_MASTER_RX_AUTOSUSP_DISABLE = 0;
  SPI_MASTER_KEEP_IO_STATE_DISABLE = 0;
  SPI_IO_SWAP_DISABLE = 0;

  HAL_SPI_STATE_RESET = 0;
  HAL_SPI_STATE_READY = 1;
  HAL_SPI_STATE_BUSY_TX = 3;
  HAL_SPI_STATE_BUSY_RX = 4;
  HAL_SPI_ERROR_NONE = 0;
  HAL_SPI_ERROR_MODF = $01;
  HAL_SPI_ERROR_OVR = $04;
  HAL_SPI_ERROR_FRE = $08;
  HAL_SPI_ERROR_FLAG = $20;
  HAL_SPI_ERROR_UDR = $80;
  HAL_SPI_ERROR_TIMEOUT = $100;
  HAL_SPI_ERROR_NOT_SUPPORTED = $400;

var
  HAL_SPI_MspInitHook: SPI_MspInitProc;
  HAL_SPI_MspDeInitHook: SPI_MspDeInitProc;

function HAL_SPI_Init(hspi: PSPI_HandleTypeDef): HAL_StatusTypeDef;
function HAL_SPI_DeInit(hspi: PSPI_HandleTypeDef): HAL_StatusTypeDef;
function HAL_SPI_Transmit(hspi: PSPI_HandleTypeDef; pData: PByte; Size: Word;
  Timeout: LongWord): HAL_StatusTypeDef;
function HAL_SPI_Receive(hspi: PSPI_HandleTypeDef; pData: PByte; Size: Word;
  Timeout: LongWord): HAL_StatusTypeDef;

implementation

uses stm32h743xx, stm32h7xx_hal;

const
  SPI_CR1 = $00;
  SPI_CR2 = $04;
  SPI_CFG1 = $08;
  SPI_CFG2 = $0C;
  SPI_IER = $10;
  SPI_SR = $14;
  SPI_IFCR = $18;
  SPI_TXDR = $20;
  SPI_RXDR = $30;
  SPI_CR1_SPE = 1;
  SPI_CR1_CSTART = 1 shl 9;
  SPI_CR1_HDDIR = 1 shl 11;
  SPI_CR1_SSI = 1 shl 12;
  SPI_CR2_TSIZE = $FFFF;
  SPI_SR_TXP = 1 shl 1;
  SPI_SR_EOT = 1 shl 3;
  SPI_SR_TXTF = 1 shl 4;
  SPI_SR_UDR = 1 shl 5;
  SPI_SR_OVR = 1 shl 6;
  SPI_SR_TIFRE = 1 shl 8;
  SPI_SR_MODF = 1 shl 9;
  SPI_SR_RX_FIFO = 7 shl 13;
  SPI_CFG1_DMAEN = 3 shl 14;
  SPI_IER_TRANSFER = $36F;

procedure SPI_WriteByte(Address: PtrUInt; Value: Byte); assembler; nostackframe; inline;
asm
  strb r1, [r0]
end;

function SPI_ReadByte(Address: PtrUInt): Byte; assembler; nostackframe; inline;
asm
  ldrb r0, [r0]
end;

function HAL_SPI_Init(hspi: PSPI_HandleTypeDef): HAL_StatusTypeDef;
var
  base: PtrUInt;
begin
  if hspi = nil then
    Exit(HAL_ERROR);
  if hspi^.Lock = HAL_LOCKED then
    Exit(HAL_BUSY);
  with hspi^.Init do
    if (hspi^.Instance <> SPI4) or (Mode <> SPI_MODE_MASTER) or
       (Direction <> SPI_DIRECTION_1LINE) or (DataSize <> SPI_DATASIZE_8BIT) or
       (NSS <> SPI_NSS_SOFT) or (NSSPMode <> SPI_NSS_PULSE_ENABLE) or
       ((BaudRatePrescaler and not LongWord(7 shl 28)) <> 0) or
       ((CLKPolarity or CLKPhase or FirstBit or TIMode or CRCCalculation or
         CRCPolynomial or NSSPolarity or FifoThreshold or TxCRCInitializationPattern or
         RxCRCInitializationPattern or MasterSSIdleness or MasterInterDataIdleness or
         MasterReceiverAutoSusp or MasterKeepIOState or IOSwap) <> 0) then
    begin
      hspi^.ErrorCode := HAL_SPI_ERROR_NOT_SUPPORTED;
      Exit(HAL_ERROR);
    end;
  if (hspi^.State = HAL_SPI_STATE_RESET) and Assigned(HAL_SPI_MspInitHook) then
  begin
    Result := HAL_SPI_MspInitHook(hspi);
    if Result <> HAL_OK then
      Exit;
  end;
  base := hspi^.Instance;
  MODIFY_REG(base + SPI_CR1, SPI_CR1_SPE, SPI_CR1_SSI);
  WRITE_REG(base + SPI_CFG1, hspi^.Init.BaudRatePrescaler or hspi^.Init.DataSize);
  with hspi^.Init do
    WRITE_REG(base + SPI_CFG2, NSSPMode or NSS or Mode or Direction);
  hspi^.ErrorCode := HAL_SPI_ERROR_NONE;
  hspi^.State := HAL_SPI_STATE_READY;
  Result := HAL_OK;
end;

function HAL_SPI_DeInit(hspi: PSPI_HandleTypeDef): HAL_StatusTypeDef;
begin
  if (hspi = nil) or (hspi^.Instance <> SPI4) then
    Exit(HAL_ERROR);
  if hspi^.Lock = HAL_LOCKED then
    Exit(HAL_BUSY);
  if hspi^.State <> HAL_SPI_STATE_RESET then
  begin
    MODIFY_REG(hspi^.Instance + SPI_CR1, SPI_CR1_SPE, 0);
    if Assigned(HAL_SPI_MspDeInitHook) then
      HAL_SPI_MspDeInitHook(hspi);
    hspi^.State := HAL_SPI_STATE_RESET;
  end;
  hspi^.ErrorCode := HAL_SPI_ERROR_NONE;
  Result := HAL_OK;
end;

function SPI_WaitOnFlagUntilTimeout(base: PtrUInt; Flag, Faults, TickStart,
  Timeout: LongWord): Boolean; inline;
var
  status: LongWord;
begin
  repeat
    status := READ_REG(base + SPI_SR);
    if (status and Faults) <> 0 then
      Exit(False);
    if (status and Flag) <> 0 then
      Exit(True);
  until (Timeout <> HAL_MAX_DELAY) and (LongWord(HAL_GetTick - TickStart) >= Timeout);
  Result := False;
end;

procedure SPI_CloseTransfer(hspi: PSPI_HandleTypeDef; Faults: LongWord);
var
  base: PtrUInt;
  status: LongWord;
begin
  base := hspi^.Instance;
  status := READ_REG(base + SPI_SR) and Faults;
  WRITE_REG(base + SPI_IFCR, SPI_SR_EOT or SPI_SR_TXTF);
  MODIFY_REG(base + SPI_CR1, SPI_CR1_SPE, 0);
  MODIFY_REG(base + SPI_IER, SPI_IER_TRANSFER, 0);
  MODIFY_REG(base + SPI_CFG1, SPI_CFG1_DMAEN, 0);
  if status <> 0 then
  begin
    WRITE_REG(base + SPI_IFCR, status);
    hspi^.ErrorCode := HAL_SPI_ERROR_NONE;
    if (status and SPI_SR_UDR) <> 0 then
      hspi^.ErrorCode := hspi^.ErrorCode or HAL_SPI_ERROR_UDR;
    if (status and SPI_SR_OVR) <> 0 then
      hspi^.ErrorCode := hspi^.ErrorCode or HAL_SPI_ERROR_OVR;
    if (status and SPI_SR_TIFRE) <> 0 then
      hspi^.ErrorCode := hspi^.ErrorCode or HAL_SPI_ERROR_FRE;
    if (status and SPI_SR_MODF) <> 0 then
      hspi^.ErrorCode := hspi^.ErrorCode or HAL_SPI_ERROR_MODF;
  end;
  hspi^.State := HAL_SPI_STATE_READY;
  hspi^.Lock := HAL_UNLOCKED;
end;

function SPI_Transfer(hspi: PSPI_HandleTypeDef; pData: PByte; Size: Word;
  Timeout: LongWord; Transmit: Boolean): HAL_StatusTypeDef;
var
  base, dataRegister: PtrUInt;
  tickstart, readyFlag, faults, direction, remaining: LongWord;
begin
  if (hspi = nil) or (hspi^.Instance <> SPI4) or (pData = nil) or (Size = 0) then
    Exit(HAL_ERROR);
  if (hspi^.Lock = HAL_LOCKED) or (hspi^.State <> HAL_SPI_STATE_READY) then
    Exit(HAL_BUSY);
  hspi^.Lock := HAL_LOCKED;
  hspi^.ErrorCode := HAL_SPI_ERROR_NONE;
  base := hspi^.Instance;
  tickstart := HAL_GetTick;
  faults := SPI_SR_TIFRE or SPI_SR_MODF;
  if Transmit then
  begin
    hspi^.State := HAL_SPI_STATE_BUSY_TX;
    direction := SPI_CR1_HDDIR;
    readyFlag := SPI_SR_TXP;
    faults := faults or SPI_SR_UDR;
    dataRegister := base + SPI_TXDR;
  end
  else
  begin
    hspi^.State := HAL_SPI_STATE_BUSY_RX;
    direction := 0;
    readyFlag := SPI_SR_RX_FIFO;
    faults := faults or SPI_SR_OVR;
    dataRegister := base + SPI_RXDR;
  end;
  MODIFY_REG(base + SPI_CR1, SPI_CR1_HDDIR, direction);
  MODIFY_REG(base + SPI_CR2, SPI_CR2_TSIZE, Size);
  MODIFY_REG(base + SPI_CR1, 0, SPI_CR1_SPE);
  MODIFY_REG(base + SPI_CR1, 0, SPI_CR1_CSTART);
  remaining := Size;
  while remaining <> 0 do
  begin
    if not SPI_WaitOnFlagUntilTimeout(base, readyFlag, faults, tickstart, Timeout) then
    begin
      hspi^.ErrorCode := HAL_SPI_ERROR_TIMEOUT;
      Break;
    end;
    if Transmit then
      SPI_WriteByte(dataRegister, pData^)
    else
      pData^ := SPI_ReadByte(dataRegister);
    Inc(pData);
    Dec(remaining);
  end;
  if Transmit and (remaining = 0) and
     not SPI_WaitOnFlagUntilTimeout(base, SPI_SR_EOT, faults, tickstart, Timeout) then
    hspi^.ErrorCode := HAL_SPI_ERROR_FLAG;
  SPI_CloseTransfer(hspi, faults);
  if hspi^.ErrorCode <> HAL_SPI_ERROR_NONE then
    Exit(HAL_ERROR);
  Result := HAL_OK;
end;

function HAL_SPI_Transmit(hspi: PSPI_HandleTypeDef; pData: PByte; Size: Word;
  Timeout: LongWord): HAL_StatusTypeDef;
begin
  Result := SPI_Transfer(hspi, pData, Size, Timeout, True);
end;

function HAL_SPI_Receive(hspi: PSPI_HandleTypeDef; pData: PByte; Size: Word;
  Timeout: LongWord): HAL_StatusTypeDef;
begin
  Result := SPI_Transfer(hspi, pData, Size, Timeout, False);
end;

end.
