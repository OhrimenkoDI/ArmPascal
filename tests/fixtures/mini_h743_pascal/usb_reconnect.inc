{ Two USB enumerations per boot. Media remain attached and read-only.
  Layout in 32-bit words: 8 header, 2 * (duration, DCFG, DCTL, 101 stats). }
procedure Reconnect(OutWords: PLongWord);
var
  Pass, Offset, Started, Elapsed: LongWord;
begin
  OutWords[1] := 5;
  if SizeOf(TMSCUsbStats) <> 101*4 then Exit;
  for Pass := 0 to 1 do
  begin
    OutWords[1] := 6 + Pass*2;
    {$ifdef SD_USB_TIMING}TimingReset;{$endif}
    if MSCUsbStart <> 0 then Exit;
    Offset := 8+Pass*104;
    Started := HAL_GetTick;
    repeat
      MSCUsbPoll;
      Elapsed := HAL_GetTick-Started;
      if (Elapsed >= 6000) and
         (MSCUsbStats.Commands = MSCUsbStats.Good+MSCUsbStats.Failed+MSCUsbStats.PhaseErrors) then Break;
    until Elapsed >= 7500;
    OutWords[Offset] := Elapsed;
    OutWords[Offset+1] := Rd($40080800);
    Move(MSCUsbStats, OutWords[Offset+3], SizeOf(TMSCUsbStats));
    {$ifdef SD_USB_TIMING}TimingSave(@OutWords[216+Pass*400]);{$endif}
    MSCUsbStop;
    OutWords[Offset+2] := Rd($40080804);
    OutWords[1] := 7 + Pass*2;
    if (OutWords[Offset+2] and 2) = 0 then Exit;
    if Pass = 0 then HAL_Delay(2000);
  end;
  OutWords[1] := 0;
  OutWords[0] := $52454332;
end;
