{ STM32H743 QUADSPI polling subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_qspi;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  QSPI_InitTypeDef = record
    ClockPrescaler, FifoThreshold, SampleShifting, FlashSize: LongWord;
    ChipSelectHighTime, ClockMode, FlashID, DualFlash: LongWord;
  end;
  QSPI_CommandTypeDef = record
    Instruction, Address, AlternateBytes, AddressSize, AlternateBytesSize: LongWord;
    DummyCycles, InstructionMode, AddressMode, AlternateByteMode, DataMode: LongWord;
    NbData, DdrMode, DdrHoldHalfCycle, SIOOMode: LongWord;
  end;
  PQSPI_CommandTypeDef = ^QSPI_CommandTypeDef;
  QSPI_AutoPollingTypeDef = record
    Match, Mask, Interval, StatusBytesSize, MatchMode, AutomaticStop: LongWord;
  end;
  PQSPI_AutoPollingTypeDef = ^QSPI_AutoPollingTypeDef;
  QSPI_MemoryMappedTypeDef = record
    TimeOutPeriod, TimeOutActivation: LongWord;
  end;
  PQSPI_MemoryMappedTypeDef = ^QSPI_MemoryMappedTypeDef;
  QSPI_HandleTypeDef = record
    Instance: PtrUInt;
    Init: QSPI_InitTypeDef;
    State: LongWord;
    DataPending: Boolean;
  end;
  PQSPI_HandleTypeDef = ^QSPI_HandleTypeDef;
  QSPI_MspProc = procedure(hqspi: PQSPI_HandleTypeDef);

const
  QUADSPI = $52005000;
  HAL_QPSI_TIMEOUT_DEFAULT_VALUE = 5000;
  QSPI_SAMPLE_SHIFTING_NONE = 0;
  QSPI_SAMPLE_SHIFTING_HALFCYCLE = 1 shl 4;
  QSPI_CS_HIGH_TIME_8_CYCLE = 7 shl 8;
  QSPI_CLOCK_MODE_0 = 0;
  QSPI_CLOCK_MODE_3 = 1;
  QSPI_FLASH_ID_1 = 0;
  QSPI_DUALFLASH_DISABLE = 0;
  QSPI_INSTRUCTION_NONE = 0;
  QSPI_INSTRUCTION_1_LINE = 1 shl 8;
  QSPI_INSTRUCTION_4_LINES = 3 shl 8;
  QSPI_ADDRESS_NONE = 0;
  QSPI_ADDRESS_1_LINE = 1 shl 10;
  QSPI_ADDRESS_4_LINES = 3 shl 10;
  QSPI_ADDRESS_24_BITS = 2 shl 12;
  QSPI_ALTERNATE_BYTES_NONE = 0;
  QSPI_ALTERNATE_BYTES_4_LINES = 3 shl 14;
  QSPI_ALTERNATE_BYTES_8_BITS = 0;
  QSPI_DATA_NONE = 0;
  QSPI_DATA_1_LINE = 1 shl 24;
  QSPI_DATA_4_LINES = 3 shl 24;
  QSPI_DDR_MODE_DISABLE = 0;
  QSPI_DDR_MODE_ENABLE = LongWord(1) shl 31;
  QSPI_DDR_HHC_ANALOG_DELAY = 0;
  QSPI_DDR_HHC_HALF_CLK_DELAY = 1 shl 30;
  QSPI_SIOO_INST_EVERY_CMD = 0;
  QSPI_SIOO_INST_ONLY_FIRST_CMD = 1 shl 28;
  QSPI_MATCH_MODE_AND = 0;
  QSPI_MATCH_MODE_OR = 1 shl 23;
  QSPI_AUTOMATIC_STOP_ENABLE = 1 shl 22;
  QSPI_TIMEOUT_COUNTER_DISABLE = 0;
  QSPI_TIMEOUT_COUNTER_ENABLE = 1 shl 3;

var
  HAL_QSPI_MspInitHook, HAL_QSPI_MspDeInitHook: QSPI_MspProc;

function HAL_QSPI_Init(hqspi: PQSPI_HandleTypeDef): HAL_StatusTypeDef;
function HAL_QSPI_DeInit(hqspi: PQSPI_HandleTypeDef): HAL_StatusTypeDef;
function HAL_QSPI_Abort(hqspi: PQSPI_HandleTypeDef): HAL_StatusTypeDef;
function HAL_QSPI_Command(hqspi: PQSPI_HandleTypeDef; cmd: PQSPI_CommandTypeDef;
  Timeout: LongWord): HAL_StatusTypeDef;
function HAL_QSPI_Receive(hqspi: PQSPI_HandleTypeDef; pData: PByte; Timeout: LongWord): HAL_StatusTypeDef;
function HAL_QSPI_Transmit(hqspi: PQSPI_HandleTypeDef; pData: PByte; Timeout: LongWord): HAL_StatusTypeDef;
function HAL_QSPI_AutoPolling(hqspi: PQSPI_HandleTypeDef; cmd: PQSPI_CommandTypeDef;
  cfg: PQSPI_AutoPollingTypeDef; Timeout: LongWord): HAL_StatusTypeDef;
function HAL_QSPI_MemoryMapped(hqspi: PQSPI_HandleTypeDef; cmd: PQSPI_CommandTypeDef;
  cfg: PQSPI_MemoryMappedTypeDef): HAL_StatusTypeDef;

implementation

uses stm32h743xx, stm32h7xx_hal;

const
  CR = QUADSPI + $00;
  DCR = QUADSPI + $04;
  SR = QUADSPI + $08;
  FCR = QUADSPI + $0C;
  DLR = QUADSPI + $10;
  CCR = QUADSPI + $14;
  AR = QUADSPI + $18;
  ABR = QUADSPI + $1C;
  DR = QUADSPI + $20;
  PSMKR = QUADSPI + $24;
  PSMAR = QUADSPI + $28;
  PIR = QUADSPI + $2C;
  LPTR = QUADSPI + $30;
  QSPI_FLAG_TE = 1;
  QSPI_FLAG_TC = 2;
  QSPI_FLAG_FT = 4;
  QSPI_FLAG_SM = 8;
  QSPI_FLAG_TO = 16;
  QSPI_FLAG_BUSY = 32;
  QSPI_ClearFlags = QSPI_FLAG_TE or QSPI_FLAG_TC or QSPI_FLAG_SM or QSPI_FLAG_TO;
  QSPI_FMODE = 3 shl 26;
  QSPI_IndirectWrite = 0;
  QSPI_IndirectRead = 1 shl 26;
  QSPI_Polling = 2 shl 26;
  QSPI_Mapped = 3 shl 26;
  QSPI_Reset = 0;
  QSPI_Ready = 1;
  QSPI_MappedState = 2;
  QSPI_AbortBit = 2;

function ReadData(Address: PtrUInt): Byte; assembler; nostackframe;
asm
  ldrb r0, [r0]
end;

procedure WriteData(Address: PtrUInt; Value: Byte); assembler; nostackframe;
asm
  strb r1, [r0]
end;

function WaitFlag(Flags: LongWord; Wanted: Boolean; StartTick, Timeout: LongWord): HAL_StatusTypeDef;
var
  status: LongWord;
begin
  repeat
    status := READ_REG(SR);
    if (status and QSPI_FLAG_TE) <> 0 then
    begin
      WRITE_REG(FCR, QSPI_FLAG_TE);
      Exit(HAL_ERROR);
    end;
    if ((status and Flags) <> 0) = Wanted then
      Exit(HAL_OK);
  until (Timeout <> HAL_MAX_DELAY) and
    ((Timeout = 0) or (LongWord(HAL_GetTick - StartTick) > Timeout));
  Result := HAL_TIMEOUT;
end;

function ValidHandle(hqspi: PQSPI_HandleTypeDef): Boolean; inline;
begin
  Result := (hqspi <> nil) and (hqspi^.Instance = QUADSPI);
end;

function ValidCommand(cmd: PQSPI_CommandTypeDef; NeedsLength: Boolean): Boolean;
begin
  Result := (cmd <> nil) and (cmd^.Instruction <= $FF) and (cmd^.DummyCycles <= 31) and
    ((cmd^.InstructionMode and not LongWord($300)) = 0) and
    ((cmd^.AddressMode and not LongWord($C00)) = 0) and
    ((cmd^.AddressSize and not LongWord($3000)) = 0) and
    ((cmd^.AlternateByteMode and not LongWord($C000)) = 0) and
    ((cmd^.AlternateBytesSize and not LongWord($30000)) = 0) and
    ((cmd^.DataMode and not LongWord($03000000)) = 0) and
    ((cmd^.DdrMode and not QSPI_DDR_MODE_ENABLE) = 0) and
    ((cmd^.DdrHoldHalfCycle and not LongWord(QSPI_DDR_HHC_HALF_CLK_DELAY)) = 0) and
    ((cmd^.SIOOMode and not LongWord(QSPI_SIOO_INST_ONLY_FIRST_CMD)) = 0) and
    ((not NeedsLength) or (cmd^.DataMode = QSPI_DATA_NONE) or (cmd^.NbData <> 0));
end;

procedure QSPI_Config(cmd: PQSPI_CommandTypeDef; Mode: LongWord);
var
  bits: LongWord;
begin
  with cmd^ do
  begin
    if (DataMode <> QSPI_DATA_NONE) and (Mode <> QSPI_Mapped) then
      WRITE_REG(DLR, NbData - 1);
    bits := Mode or DdrMode or DdrHoldHalfCycle or SIOOMode or DataMode or
      (DummyCycles shl 18) or AlternateByteMode or AddressMode or InstructionMode;
    if AlternateByteMode <> QSPI_ALTERNATE_BYTES_NONE then
    begin
      WRITE_REG(ABR, AlternateBytes);
      bits := bits or AlternateBytesSize;
    end;
    if AddressMode <> QSPI_ADDRESS_NONE then
      bits := bits or AddressSize;
    if InstructionMode <> QSPI_INSTRUCTION_NONE then
      bits := bits or Instruction;
    WRITE_REG(CCR, bits);
    if (AddressMode <> QSPI_ADDRESS_NONE) and (Mode <> QSPI_Mapped) then
      WRITE_REG(AR, Address);
  end;
end;

function HAL_QSPI_Init(hqspi: PQSPI_HandleTypeDef): HAL_StatusTypeDef;
begin
  if not ValidHandle(hqspi) then
    Exit(HAL_ERROR);
  with hqspi^.Init do
  begin
    if (ClockPrescaler > 255) or (FifoThreshold = 0) or (FifoThreshold > 32) or (FlashSize > 31) or
       (FlashID <> QSPI_FLASH_ID_1) or (DualFlash <> QSPI_DUALFLASH_DISABLE) or
       ((ClockMode and not LongWord(1)) <> 0) or
       ((SampleShifting and not LongWord(QSPI_SAMPLE_SHIFTING_HALFCYCLE)) <> 0) or
       ((ChipSelectHighTime and not LongWord($700)) <> 0) then
      Exit(HAL_ERROR);
    if (hqspi^.State = QSPI_Reset) and Assigned(HAL_QSPI_MspInitHook) then
      HAL_QSPI_MspInitHook(hqspi);
    WRITE_REG(FCR, QSPI_ClearFlags);
    Result := WaitFlag(QSPI_FLAG_BUSY, False, HAL_GetTick, HAL_QPSI_TIMEOUT_DEFAULT_VALUE);
    if Result <> HAL_OK then
      Exit;
    MODIFY_REG(CR, $FF001FDF, (ClockPrescaler shl 24) or ((FifoThreshold - 1) shl 8) or SampleShifting);
    MODIFY_REG(DCR, $1F0701, (FlashSize shl 16) or ChipSelectHighTime or ClockMode);
    MODIFY_REG(CR, 0, 1);
  end;
  hqspi^.DataPending := False;
  hqspi^.State := QSPI_Ready;
end;

function HAL_QSPI_Abort(hqspi: PQSPI_HandleTypeDef): HAL_StatusTypeDef;
var
  start: LongWord;
begin
  if not ValidHandle(hqspi) or (hqspi^.State = QSPI_Reset) then
    Exit(HAL_ERROR);
  hqspi^.DataPending := False;
  WRITE_REG(FCR, QSPI_ClearFlags);
  start := HAL_GetTick;
  if (READ_REG(SR) and QSPI_FLAG_BUSY) <> 0 then
  begin
    MODIFY_REG(CR, 0, QSPI_AbortBit);
    Result := WaitFlag(QSPI_FLAG_TC, True, start, HAL_QPSI_TIMEOUT_DEFAULT_VALUE);
    if Result <> HAL_OK then
      Exit;
    WRITE_REG(FCR, QSPI_FLAG_TC);
    Result := WaitFlag(QSPI_FLAG_BUSY, False, start, HAL_QPSI_TIMEOUT_DEFAULT_VALUE);
    if Result <> HAL_OK then
      Exit;
  end;
  hqspi^.State := QSPI_Ready;
  Result := HAL_OK;
end;

function HAL_QSPI_DeInit(hqspi: PQSPI_HandleTypeDef): HAL_StatusTypeDef;
begin
  Result := HAL_QSPI_Abort(hqspi);
  if Result <> HAL_OK then
    Exit;
  MODIFY_REG(CR, 1, 0);
  if Assigned(HAL_QSPI_MspDeInitHook) then
    HAL_QSPI_MspDeInitHook(hqspi);
  hqspi^.State := QSPI_Reset;
end;

function HAL_QSPI_Command(hqspi: PQSPI_HandleTypeDef; cmd: PQSPI_CommandTypeDef;
  Timeout: LongWord): HAL_StatusTypeDef;
var
  start: LongWord;
begin
  if not ValidHandle(hqspi) or not ValidCommand(cmd, True) then
    Exit(HAL_ERROR);
  if (hqspi^.State <> QSPI_Ready) or hqspi^.DataPending then
    Exit(HAL_BUSY);
  WRITE_REG(FCR, QSPI_ClearFlags);
  start := HAL_GetTick;
  Result := WaitFlag(QSPI_FLAG_BUSY, False, start, Timeout);
  if Result <> HAL_OK then
    Exit;
  QSPI_Config(cmd, QSPI_IndirectWrite);
  if cmd^.DataMode <> QSPI_DATA_NONE then
  begin
    hqspi^.DataPending := True;
    Exit;
  end;
  Result := WaitFlag(QSPI_FLAG_TC, True, start, Timeout);
  if Result = HAL_OK then
    WRITE_REG(FCR, QSPI_FLAG_TC);
end;

function TransferData(hqspi: PQSPI_HandleTypeDef; pData: PByte; Timeout: LongWord;
  Reading: Boolean): HAL_StatusTypeDef;
var
  count, start, flags, address: LongWord;
begin
  if not ValidHandle(hqspi) or (pData = nil) or not hqspi^.DataPending then
    Exit(HAL_ERROR);
  hqspi^.DataPending := False;
  count := READ_REG(DLR) + 1;
  start := HAL_GetTick;
  flags := QSPI_FLAG_FT;
  if Reading then
  begin
    flags := flags or QSPI_FLAG_TC;
    address := READ_REG(AR);
    MODIFY_REG(CCR, QSPI_FMODE, QSPI_IndirectRead);
    WRITE_REG(AR, address);
  end;
  while count <> 0 do
  begin
    Result := WaitFlag(flags, True, start, Timeout);
    if Result <> HAL_OK then
      Exit;
    if Reading then
      pData^ := ReadData(DR)
    else
      WriteData(DR, pData^);
    Inc(pData);
    Dec(count);
  end;
  Result := WaitFlag(QSPI_FLAG_TC, True, start, Timeout);
  if Result = HAL_OK then
    WRITE_REG(FCR, QSPI_FLAG_TC);
end;

function HAL_QSPI_Receive(hqspi: PQSPI_HandleTypeDef; pData: PByte; Timeout: LongWord): HAL_StatusTypeDef;
begin
  Result := TransferData(hqspi, pData, Timeout, True);
end;

function HAL_QSPI_Transmit(hqspi: PQSPI_HandleTypeDef; pData: PByte; Timeout: LongWord): HAL_StatusTypeDef;
begin
  Result := TransferData(hqspi, pData, Timeout, False);
end;

function HAL_QSPI_AutoPolling(hqspi: PQSPI_HandleTypeDef; cmd: PQSPI_CommandTypeDef;
  cfg: PQSPI_AutoPollingTypeDef; Timeout: LongWord): HAL_StatusTypeDef;
var
  config: QSPI_CommandTypeDef;
  start: LongWord;
begin
  if not ValidHandle(hqspi) or not ValidCommand(cmd, False) or (cfg = nil) or
     (cmd^.DataMode = QSPI_DATA_NONE) or (cfg^.StatusBytesSize = 0) or (cfg^.StatusBytesSize > 4) or
     (cfg^.Interval > $FFFF) or ((cfg^.MatchMode and not LongWord(QSPI_MATCH_MODE_OR)) <> 0) then
    Exit(HAL_ERROR);
  if (hqspi^.State <> QSPI_Ready) or hqspi^.DataPending then
    Exit(HAL_BUSY);
  WRITE_REG(FCR, QSPI_ClearFlags);
  start := HAL_GetTick;
  Result := WaitFlag(QSPI_FLAG_BUSY, False, start, Timeout);
  if Result <> HAL_OK then
    Exit;
  WRITE_REG(PSMAR, cfg^.Match);
  WRITE_REG(PSMKR, cfg^.Mask);
  WRITE_REG(PIR, cfg^.Interval);
  MODIFY_REG(CR, QSPI_MATCH_MODE_OR or QSPI_AUTOMATIC_STOP_ENABLE, cfg^.MatchMode or QSPI_AUTOMATIC_STOP_ENABLE);
  config := cmd^;
  config.NbData := cfg^.StatusBytesSize;
  QSPI_Config(@config, QSPI_Polling);
  Result := WaitFlag(QSPI_FLAG_SM, True, start, Timeout);
  if Result = HAL_OK then
    WRITE_REG(FCR, QSPI_FLAG_SM);
end;

function HAL_QSPI_MemoryMapped(hqspi: PQSPI_HandleTypeDef; cmd: PQSPI_CommandTypeDef;
  cfg: PQSPI_MemoryMappedTypeDef): HAL_StatusTypeDef;
begin
  if not ValidHandle(hqspi) or not ValidCommand(cmd, False) or (cfg = nil) or
     (cmd^.DataMode = QSPI_DATA_NONE) or ((cfg^.TimeOutActivation and not LongWord(QSPI_TIMEOUT_COUNTER_ENABLE)) <> 0) or
     (cfg^.TimeOutPeriod > $FFFF) then
    Exit(HAL_ERROR);
  if (hqspi^.State <> QSPI_Ready) or hqspi^.DataPending then
    Exit(HAL_BUSY);
  WRITE_REG(FCR, QSPI_ClearFlags);
  Result := WaitFlag(QSPI_FLAG_BUSY, False, HAL_GetTick, HAL_QPSI_TIMEOUT_DEFAULT_VALUE);
  if Result <> HAL_OK then
    Exit;
  if cfg^.TimeOutActivation <> 0 then
    WRITE_REG(LPTR, cfg^.TimeOutPeriod);
  MODIFY_REG(CR, QSPI_TIMEOUT_COUNTER_ENABLE, cfg^.TimeOutActivation);
  QSPI_Config(cmd, QSPI_Mapped);
  hqspi^.State := QSPI_MappedState;
end;

end.
