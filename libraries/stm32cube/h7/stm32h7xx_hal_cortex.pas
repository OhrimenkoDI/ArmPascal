{ STM32H7 HAL Cortex-M7 subset. Copyright (c) STMicroelectronics. BSD-3-Clause. }
unit stm32h7xx_hal_cortex;
{$mode objfpc}{$H-}

interface

type
  MPU_Region_InitTypeDef = record
    Enable, Number: Byte;
    BaseAddress: LongWord;
    Size, SubRegionDisable, TypeExtField, AccessPermission: Byte;
    DisableExec, IsShareable, IsCacheable, IsBufferable: Byte;
  end;
  PMPU_Region_InitTypeDef = ^MPU_Region_InitTypeDef;

const
  MPU_REGION_ENABLE = 1;
  MPU_REGION_NUMBER0 = 0;
  MPU_REGION_NUMBER1 = 1;
  MPU_REGION_SIZE_256MB = 27;
  MPU_REGION_SIZE_8MB = 22;
  MPU_REGION_NO_ACCESS = 0;
  MPU_REGION_PRIV_RO = 5;
  MPU_ACCESS_NOT_BUFFERABLE = 0;
  MPU_ACCESS_BUFFERABLE = 1;
  MPU_ACCESS_NOT_CACHEABLE = 0;
  MPU_ACCESS_CACHEABLE = 1;
  MPU_ACCESS_NOT_SHAREABLE = 0;
  MPU_INSTRUCTION_ACCESS_DISABLE = 1;
  MPU_INSTRUCTION_ACCESS_ENABLE = 0;
  MPU_TEX_LEVEL1 = 1;
  MPU_PRIVILEGED_DEFAULT = 4;

procedure HAL_MPU_Disable;
procedure HAL_MPU_ConfigRegion(MPU_Init: PMPU_Region_InitTypeDef);
procedure HAL_MPU_Enable(MPU_Control: LongWord);

implementation

uses core_cm7, stm32h743xx;

const
  SCB_SHCSR = $E000ED24;
  MPU_CTRL = $E000ED94;
  MPU_RNR = $E000ED98;
  MPU_RBAR = $E000ED9C;
  MPU_RASR = $E000EDA0;
  SCB_SHCSR_MEMFAULTENA_Msk = 1 shl 16;

procedure HAL_MPU_Disable;
begin
  __DMB;
  MODIFY_REG(SCB_SHCSR, SCB_SHCSR_MEMFAULTENA_Msk, 0);
  WRITE_REG(MPU_CTRL, 0);
  __DSB;
  __ISB;
end;

procedure HAL_MPU_ConfigRegion(MPU_Init: PMPU_Region_InitTypeDef);
begin
  with MPU_Init^ do
  begin
    WRITE_REG(MPU_RNR, Number);
    if Enable = 0 then
    begin
      WRITE_REG(MPU_RBAR, 0);
      WRITE_REG(MPU_RASR, 0);
      Exit;
    end;
    WRITE_REG(MPU_RBAR, BaseAddress);
    WRITE_REG(MPU_RASR, (LongWord(DisableExec) shl 28) or
      (LongWord(AccessPermission) shl 24) or (LongWord(TypeExtField) shl 19) or
      (LongWord(IsShareable) shl 18) or (LongWord(IsCacheable) shl 17) or
      (LongWord(IsBufferable) shl 16) or (LongWord(SubRegionDisable) shl 8) or
      (LongWord(Size) shl 1) or Enable);
  end;
end;

procedure HAL_MPU_Enable(MPU_Control: LongWord);
begin
  WRITE_REG(MPU_CTRL, MPU_Control or 1);
  MODIFY_REG(SCB_SHCSR, 0, SCB_SHCSR_MEMFAULTENA_Msk);
  __DSB;
  __ISB;
end;

end.
