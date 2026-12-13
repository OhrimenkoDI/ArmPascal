{ Polled USB OTG FS device transport for STM32H743/H750. }
unit stm32h7_usb_fs;
{$mode objfpc}{$H-}

interface

uses stm32h7xx_hal_def;

type
  TUSBSetup = packed record
    RequestType, Request: Byte;
    Value, Index, Length: Word;
  end;
  TUSBPacket = array[0..63] of Byte;
  TUSBSetupHandler = procedure(const Setup: TUSBSetup);
  TUSBOutHandler = procedure(Endpoint: Byte; const Packet: TUSBPacket; Count: Word);
  TUSBResetHandler = procedure;

function USB_Init: HAL_StatusTypeDef;
procedure USB_Disconnect;
procedure USB_Poll;
procedure USB_OpenDataEndpoint(Endpoint, Kind: Byte);
procedure USB_CloseDataEndpoint;
procedure USB_ArmOut(Endpoint: Byte);
function USB_Send(Endpoint: Byte; Data: PByte; Count: Word): Boolean;
function USB_IsInBusy(Endpoint: Byte): Boolean;
procedure USB_SetAddressAfterStatus(Address: Byte);
procedure USB_Reply(Data: PByte; Count, Requested: Word);
procedure USB_StallControl;
procedure USB_SetEndpointHalt(Address: Byte; Halt: Boolean);
function USB_EndpointHalted(Address: Byte): Boolean;

var
  USB_OnSetup: TUSBSetupHandler;
  USB_OnOut: TUSBOutHandler;
  USB_OnReset: TUSBResetHandler;

implementation

uses stm32h743xx, stm32h7xx_hal, stm32h7xx_hal_gpio, stm32h7xx_hal_rcc;

const
  USB = $40080000;
  GOTGCTL = USB;
  GAHBCFG = USB + $008;
  GUSBCFG = USB + $00C;
  GRSTCTL = USB + $010;
  GINTSTS = USB + $014;
  GINTMSK = USB + $018;
  GRXSTSP = USB + $020;
  GRXFSIZ = USB + $024;
  DIEPTXF0 = USB + $028;
  GCCFG = USB + $038;
  DIEPTXF1 = USB + $104;
  DCFG = USB + $800;
  DCTL = USB + $804;
  DIEPMSK = USB + $810;
  DOEPMSK = USB + $814;
  DAINTMSK = USB + $81C;
  PCGCCTL = USB + $E00;
  INEndpoint = USB + $900;
  OUTEndpoint = USB + $B00;
  RxFifo = USB + $1000;
  RCC_AHB1ENR = RCC_BASE + $D8;
  RCC_APB1HENR = RCC_BASE + $EC;
  CRS_CR = $40008400;
  CRS_CFGR = CRS_CR + 4;
  CRS_ICR = CRS_CR + 12;
  CRS_USB2_SOF = 3 shl 28;
  CRS_FrequencyErrorLimit = $22 shl 16;
  CRS_TrimDefault = 32 shl 8;
  CRS_AutoTrimAndCounter = (1 shl 6) or (1 shl 5);
  RXFLVL = 1 shl 4;
  USBRST = 1 shl 12;
  ENUMDNE = 1 shl 13;
  IEPINT = 1 shl 18;
  OEPINT = 1 shl 19;
  USBSUSP = 1 shl 11;
  WKUINT = LongWord(1) shl 31;
  EndpointStride = $20;
  USBAEP = 1 shl 15;
  STALL = 1 shl 21;
  CNAK = 1 shl 26;
  SNAK = 1 shl 27;
  DATA0 = 1 shl 28;
  EPDIS = 1 shl 30;
  EPENA = LongWord(1) shl 31;
  PKTCNT1 = 1 shl 19;
  XferComplete = 1;
  SetupComplete = 1 shl 3;

var
  InBusy: array[0..1] of Boolean;
  SetupPacket: TUSBSetup;
  OutPackets: array[0..1] of TUSBPacket;
  OutLengths: array[0..1] of Word;
  SetupReady, AddressPending, ControlZLP, ControlRead: Boolean;
  PendingAddress: Byte;

function WaitField(Address: PtrUInt; Mask, Expected: LongWord): Boolean;
var
  Started: LongWord;
begin
  Started := HAL_GetTick;
  repeat
    if (READ_REG(Address) and Mask) = Expected then Exit(True);
  until LongWord(HAL_GetTick - Started) >= 100;
  Result := False;
end;

function FlushFifos: Boolean;
begin
  WRITE_REG(GRSTCTL, (16 shl 6) or (1 shl 5));
  if not WaitField(GRSTCTL, 1 shl 5, 0) then Exit(False);
  WRITE_REG(GRSTCTL, 1 shl 4);
  Result := WaitField(GRSTCTL, 1 shl 4, 0);
end;

procedure PrepareSetup;
begin
  if (READ_REG(OUTEndpoint) and EPENA) = 0 then
    WRITE_REG(OUTEndpoint + $10, (3 shl 29) or PKTCNT1 or 24);
end;

procedure USB_ArmOut(Endpoint: Byte);
var
  Registers: PtrUInt;
  PacketSize: LongWord;
begin
  Registers := OUTEndpoint + Endpoint*EndpointStride;
  if (READ_REG(Registers) and EPENA) <> 0 then Exit;
  PacketSize := PKTCNT1 or 64;
  if Endpoint = 0 then PacketSize := PacketSize or (3 shl 29);
  WRITE_REG(Registers + $10, PacketSize);
  MODIFY_REG(Registers, SNAK, EPENA or CNAK);
end;

procedure USB_OpenDataEndpoint(Endpoint, Kind: Byte);
var
  Offset, Config: LongWord;
begin
  if Endpoint <> 1 then Exit;
  Offset := Endpoint*EndpointStride;
  Config := DATA0 or USBAEP or (LongWord(Kind) shl 18) or 64;
  WRITE_REG(INEndpoint + Offset, Config or (LongWord(Endpoint) shl 22) or SNAK);
  WRITE_REG(OUTEndpoint + Offset, Config or SNAK);
  MODIFY_REG(DAINTMSK, 0, (1 shl Endpoint) or (1 shl (16+Endpoint)));
  USB_ArmOut(Endpoint);
end;

procedure StopEndpoint(Address: PtrUInt);
begin
  if (READ_REG(Address) and EPENA) <> 0 then
    MODIFY_REG(Address, 0, SNAK or EPDIS)
  else
    MODIFY_REG(Address, USBAEP, SNAK);
end;

procedure USB_CloseDataEndpoint;
begin
  MODIFY_REG(DAINTMSK, $00020002, 0);
  StopEndpoint(INEndpoint + EndpointStride);
  StopEndpoint(OUTEndpoint + EndpointStride);
  InBusy[1] := False;
  OutLengths[1] := 0;
end;

function USB_Send(Endpoint: Byte; Data: PByte; Count: Word): Boolean;
var
  Registers, Fifo: PtrUInt;
  PackedWord: LongWord;
  Index, Shift: Word;
begin
  if (Endpoint > 1) or (Count > 64) or InBusy[Endpoint] or ((Count <> 0) and (Data = nil)) then Exit(False);
  Registers := INEndpoint + Endpoint*EndpointStride;
  if (READ_REG(Registers) and (EPENA or STALL)) <> 0 then Exit(False);
  if (READ_REG(Registers + $18) and $FFFF) < (Count + 3) div 4 then Exit(False);
  WRITE_REG(Registers + $10, PKTCNT1 or Count);
  InBusy[Endpoint] := True;
  MODIFY_REG(Registers, SNAK, EPENA or CNAK);
  Fifo := RxFifo + LongWord(Endpoint)*$1000;
  Index := 0;
  while Index < Count do
  begin
    PackedWord := 0;
    Shift := 0;
    while (Shift < 32) and (Index < Count) do
    begin
      PackedWord := PackedWord or (LongWord(Data[Index]) shl Shift);
      Inc(Shift, 8);
      Inc(Index);
    end;
    WRITE_REG(Fifo, PackedWord);
  end;
  Result := True;
end;

function USB_IsInBusy(Endpoint: Byte): Boolean;
begin
  Result := (Endpoint <= 1) and InBusy[Endpoint];
end;

procedure USB_SetAddressAfterStatus(Address: Byte);
begin
  PendingAddress := Address;
  AddressPending := True;
end;

procedure USB_Reply(Data: PByte; Count, Requested: Word);
begin
  if Count > Requested then Count := Requested;
  ControlRead := Requested <> 0;
  ControlZLP := (Count = 64) and (Requested > Count);
  if not USB_Send(0, Data, Count) then USB_StallControl;
end;

procedure USB_StallControl;
begin
  AddressPending := False;
  ControlZLP := False;
  ControlRead := False;
  MODIFY_REG(INEndpoint, 0, STALL);
  MODIFY_REG(OUTEndpoint, 0, STALL);
  PrepareSetup;
end;

function EndpointControl(Address: Byte): PtrUInt;
begin
  if (Address and $80) <> 0 then Result := INEndpoint
  else Result := OUTEndpoint;
  Result := Result + (Address and $0F)*EndpointStride;
end;

procedure USB_SetEndpointHalt(Address: Byte; Halt: Boolean);
begin
  if Halt then MODIFY_REG(EndpointControl(Address), 0, STALL)
  else MODIFY_REG(EndpointControl(Address), STALL, DATA0);
end;

function USB_EndpointHalted(Address: Byte): Boolean;
begin
  Result := (READ_REG(EndpointControl(Address)) and STALL) <> 0;
end;

procedure USB_Disconnect;
begin
  MODIFY_REG(DCTL, 0, 2);
end;

function USB_Init: HAL_StatusTypeDef;
var
  Pins: GPIO_InitTypeDef;
begin
  MODIFY_REG(RCC_CR, 0, 1 shl 12);
  if not WaitField(RCC_CR, 1 shl 13, 1 shl 13) then Exit(HAL_TIMEOUT);
  MODIFY_REG(RCC_D2CCIP2R, 3 shl 20, 3 shl 20);
  MODIFY_REG(RCC_APB1HENR, 0, 1 shl 1);
  READ_REG(RCC_APB1HENR);
  WRITE_REG(CRS_CR, CRS_TrimDefault);
  WRITE_REG(CRS_ICR, $0F);
  WRITE_REG(CRS_CFGR, CRS_USB2_SOF or CRS_FrequencyErrorLimit or (48000 - 1));
  WRITE_REG(CRS_CR, CRS_TrimDefault or CRS_AutoTrimAndCounter);
  MODIFY_REG(PWR_CR3, 0, 1 shl 24);
  __HAL_RCC_GPIOA_CLK_ENABLE;
  Pins := Default(GPIO_InitTypeDef);
  Pins.Pin := (1 shl 11) or (1 shl 12);
  Pins.Mode := GPIO_MODE_AF_PP;
  Pins.Alternate := 10;
  HAL_GPIO_Init(GPIOA, @Pins);
  MODIFY_REG(RCC_AHB1ENR, 0, 1 shl 27);
  READ_REG(RCC_AHB1ENR);
  MODIFY_REG(GUSBCFG, 0, 1 shl 6);
  if not WaitField(GRSTCTL, EPENA, EPENA) then Exit(HAL_TIMEOUT);
  MODIFY_REG(GRSTCTL, 0, 1);
  if not WaitField(GRSTCTL, 1, 0) then Exit(HAL_TIMEOUT);
  MODIFY_REG(GUSBCFG, (1 shl 29) or (15 shl 10), (1 shl 30) or (6 shl 10));
  HAL_Delay(50);
  USB_Disconnect;
  WRITE_REG(GAHBCFG, 0); { FIFO access and polling, no USB IRQ or DMA. }
  MODIFY_REG(GCCFG, 1 shl 21, 1 shl 16);
  MODIFY_REG(GOTGCTL, 0, (1 shl 6) or (1 shl 7));
  WRITE_REG(PCGCCTL, 0);
  WRITE_REG(DCFG, 3);
  WRITE_REG(GRXFSIZ, 128);
  WRITE_REG(DIEPTXF0, (64 shl 16) or 128);
  WRITE_REG(DIEPTXF1, (128 shl 16) or 192);
  if not FlushFifos then Exit(HAL_TIMEOUT);
  WRITE_REG(GINTSTS, $BFFFFFFF);
  WRITE_REG(GINTMSK, RXFLVL or USBRST or ENUMDNE or IEPINT or OEPINT or USBSUSP or WKUINT);
  MODIFY_REG(DCTL, 2, 0);
  Result := HAL_OK;
end;

procedure DeviceReset;
begin
  if not FlushFifos then
  begin
    USB_Disconnect;
    Exit;
  end;
  InBusy[0] := False;
  InBusy[1] := False;
  OutLengths[0] := 0;
  OutLengths[1] := 0;
  SetupReady := False;
  AddressPending := False;
  ControlZLP := False;
  ControlRead := False;
  WRITE_REG(DCFG, 3);
  USB_CloseDataEndpoint;
  WRITE_REG(INEndpoint, USBAEP or SNAK);
  WRITE_REG(OUTEndpoint, USBAEP or SNAK);
  WRITE_REG(INEndpoint + 8, $FB7F);
  WRITE_REG(OUTEndpoint + 8, $FB7F);
  WRITE_REG(INEndpoint + EndpointStride + 8, $FB7F);
  WRITE_REG(OUTEndpoint + EndpointStride + 8, $FB7F);
  WRITE_REG(DIEPMSK, XferComplete);
  WRITE_REG(DOEPMSK, XferComplete or SetupComplete);
  WRITE_REG(DAINTMSK, $00010001);
  PrepareSetup;
  if Assigned(USB_OnReset) then USB_OnReset;
end;

procedure DrainPacket;
var
  Status, PackedWord: LongWord;
  Count, Index, Shift: Word;
  Endpoint, Kind: Byte;
  Destination: PByte;
begin
  Status := READ_REG(GRXSTSP);
  Endpoint := Status and 15;
  Kind := (Status shr 17) and 15;
  Count := (Status shr 4) and $7FF;
  Destination := nil;
  if (Kind = 6) and (Endpoint = 0) and (Count = SizeOf(SetupPacket)) then
  begin
    Destination := @SetupPacket;
    SetupReady := True;
  end
  else if (Kind = 2) and (Endpoint <= 1) and (Count <= 64) then
  begin
    Destination := @OutPackets[Endpoint];
    OutLengths[Endpoint] := Count;
  end;
  Index := 0;
  while Index < Count do
  begin
    PackedWord := READ_REG(RxFifo);
    if Destination <> nil then
      for Shift := 0 to 3 do
        if Index + Shift < Count then
          Destination[Index + Shift] := Byte(PackedWord shr (8*Shift));
    Inc(Index, 4);
  end;
end;

procedure USB_Poll;
var
  Status, Flags, Endpoint, Offset: LongWord;
begin
  Status := READ_REG(GINTSTS);
  if (Status and USBRST) <> 0 then
  begin
    WRITE_REG(GINTSTS, USBRST);
    DeviceReset;
  end;
  if (Status and ENUMDNE) <> 0 then
  begin
    MODIFY_REG(DCTL, 0, 1 shl 8);
    PrepareSetup;
    WRITE_REG(GINTSTS, ENUMDNE);
  end;
  WRITE_REG(GINTSTS, Status and (USBSUSP or WKUINT));
  while (READ_REG(GINTSTS) and RXFLVL) <> 0 do DrainPacket;
  for Endpoint := 0 to 1 do
  begin
    Offset := Endpoint*EndpointStride;
    Flags := READ_REG(INEndpoint + Offset + 8) and XferComplete;
    if Flags <> 0 then
    begin
      WRITE_REG(INEndpoint + Offset + 8, Flags);
      InBusy[Endpoint] := False;
      if Endpoint = 0 then
      begin
        if AddressPending then
          MODIFY_REG(DCFG, $7F0, LongWord(PendingAddress) shl 4);
        AddressPending := False;
        if ControlZLP then
        begin
          ControlZLP := False;
          if not USB_Send(0, nil, 0) then USB_StallControl;
        end
        else if ControlRead then USB_ArmOut(0)
        else PrepareSetup;
      end;
    end;
    Flags := READ_REG(OUTEndpoint + Offset + 8) and (XferComplete or SetupComplete);
    if Flags <> 0 then WRITE_REG(OUTEndpoint + Offset + 8, Flags);
    if (Endpoint = 0) and ((Flags and SetupComplete) <> 0) and SetupReady then
    begin
      SetupReady := False;
      OutLengths[0] := 0;
      AddressPending := False;
      ControlZLP := False;
      ControlRead := False;
      InBusy[0] := False;
      MODIFY_REG(INEndpoint, STALL, 0);
      MODIFY_REG(OUTEndpoint, STALL, 0);
      if Assigned(USB_OnSetup) then USB_OnSetup(SetupPacket) else USB_StallControl;
    end
    else if (Flags and XferComplete) <> 0 then
    begin
      if (OutLengths[Endpoint] <> 0) and Assigned(USB_OnOut) then
        USB_OnOut(Endpoint, OutPackets[Endpoint], OutLengths[Endpoint])
      else if Endpoint = 0 then PrepareSetup;
      OutLengths[Endpoint] := 0;
    end;
  end;
end;

end.
