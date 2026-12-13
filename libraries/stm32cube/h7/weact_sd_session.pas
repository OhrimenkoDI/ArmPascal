{ One serialized command. BOT must validate host direction and length before
  calling SessionIn or SessionOut. Abort preserves per-LUN sense information. }
unit weact_sd_session;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def, weact_sd_storage, weact_msc_scsi;

{$I weact_msc_session.inc}
end.
