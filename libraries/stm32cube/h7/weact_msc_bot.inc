{ USB MSC Bulk-Only Transport, USB-IF rev 1.0 sections 5, 6.
  One polled FS endpoint pair, 64 byte packets. Keep the record in AXI SRAM.
  Only arm OUT when BotCanReceive. Retry BotNextIn until USB_Send accepts it,
  then call BotAck only on actual IN completion. Cancel pending USB transfers
  before bus/class reset. Mirror Halt bits in hardware and notify BotClear
  when the host clears the endpoint halt. }
const
  botIdle = 0;
  botRead = 1;
  botWrite = 2;
  botStatus = 3;
  botRecovery = 4;
  botHaltIn = 1;
  botHaltOut = 2;
  botMaxLun = MSC_MaxLun;
  {$if declared(TMSCReadBatch)}
  botBufferSize = SizeOf(TMSCReadBatch);
  {$else}
  botBufferSize = MSC_BlockSize;
  {$endif}

type
  TBot = record
    Session: TMSCSession;
    Residue, Offset, Available: LongWord;
    Phase, Halt, Pending: Byte;
    Status: array[0..12] of Byte;
    Buffer: array[0..botBufferSize+30] of Byte;
  end;

procedure BotReset(var B: TBot);
procedure BotClassReset(var B: TBot);
procedure BotClear(var B: TBot; Pipe: Byte);
function BotCanReceive(constref B: TBot): Boolean;
function BotReceive(var B: TBot; Data: PByte; Count: Word): Boolean;
function BotNextIn(var B: TBot; out Data: PByte): Byte;
function BotAck(var B: TBot): Boolean;

implementation

type
  PBlock = ^TMSCBlock;
  {$if declared(TMSCReadBatch)}
  PBatch = ^TMSCReadBatch;
  {$endif}

function BlockPtr(var B: TBot): PBlock; inline;
begin
  Result := PBlock((PtrUInt(@B.Buffer[0])+31) and not PtrUInt(31));
end;

procedure Cancel(var B: TBot);
begin
  SessionAbort(B.Session);
  B.Pending := 0;
  B.Offset := 0;
  B.Available := 0;
end;

procedure BotClassReset(var B: TBot);
begin
  Cancel(B);
  B.Phase := botIdle;
  B.Residue := 0;
end;

procedure BotReset(var B: TBot);
begin
  B.Halt := 0;
  SessionReset(B.Session);
  BotClassReset(B);
end;

procedure BotClear(var B: TBot; Pipe: Byte);
begin
  if B.Phase = botRecovery then Exit;
  if (Pipe = botHaltIn) or (Pipe = botHaltOut) then
    B.Halt := B.Halt and not Pipe;
end;

function BotCanReceive(constref B: TBot): Boolean;
begin
  Result := (B.Halt = 0) and ((B.Phase = botIdle) or (B.Phase = botWrite));
end;

procedure Recover(var B: TBot);
begin
  Cancel(B);
  B.Phase := botRecovery;
  B.Halt := botHaltIn or botHaltOut;
end;

procedure Finish(var B: TBot; Code, Pipe: Byte);
var I: Byte;
begin
  Cancel(B);
  B.Phase := botStatus;
  if B.Residue <> 0 then B.Halt := Pipe;
  B.Status[0] := $55;
  B.Status[1] := $53;
  B.Status[2] := $42;
  B.Status[3] := $53;
  for I := 0 to 3 do B.Status[8+I] := Byte(B.Residue shr (I*8));
  B.Status[12] := Code;
end;

procedure Command(var B: TBot; P: PByte; Count: Word);
var
  Cdb: TScsiCdb;
  Pipe, I: Byte;
  WantWrite: Boolean;
begin
  if (Count <> 31) or (P = nil) then begin Recover(B); Exit; end;
  if (P[0] <> $55) or (P[1] <> $53) or (P[2] <> $42) or (P[3] <> $43)
    or ((P[12] and $7F) <> 0) or (P[13] > MSC_MaxLun)
    or (P[14] = 0) or (P[14] > 16) then begin Recover(B); Exit; end;
  B.Residue := 0;
  for I := 0 to 3 do
  begin
    B.Status[4+I] := P[4+I];
    B.Residue := B.Residue or (LongWord(P[8+I]) shl (I*8));
  end;
  if P[12] = $80 then Pipe := botHaltIn else Pipe := botHaltOut;
  Move(P[15], Cdb[0], SizeOf(Cdb));
  { Some USBSTOR READ CAPACITY(10) requests repeat the CBW LUN in the
    high bits of byte 1. Accept only an exact match, never reroute. }
  if (Cdb[0] = $25) and (P[13] <> 0) and (Cdb[1] = P[13] shl 5) then Cdb[1] := 0;
  if not SessionBegin(B.Session, P[13], P[14], Cdb) then
  begin
    Finish(B, 1, Pipe);
    Exit;
  end;
  { Cases 1, 4, 9. Direction is ignored for zero host length. }
  if B.Session.Plan.Bytes = 0 then begin Finish(B, 0, Pipe); Exit; end;
  WantWrite := B.Session.Plan.Action = scWrite;
  { Cases 2, 3, 7, 8, 10, 13. Reject before touching the medium. }
  if (B.Residue < B.Session.Plan.Bytes) or (WantWrite <> (Pipe = botHaltOut)) then
    Finish(B, 2, Pipe)
  else if WantWrite then B.Phase := botWrite
  else B.Phase := botRead;
end;

function BotReceive(var B: TBot; Data: PByte; Count: Word): Boolean;
begin
  Result := BotCanReceive(B);
  if not Result then Exit;
  if B.Phase = botIdle then begin Command(B, Data, Count); Exit; end;
  { Cases 11 and 12. All supported media have whole 64-byte packets. }
  if (Data = nil) or (Count <> 64) then begin Finish(B, 2, botHaltOut); Exit; end;
  Move(Data^, BlockPtr(B)^[B.Offset], 64);
  Inc(B.Offset, 64);
  if B.Offset <> MSC_BlockSize then Exit;
  if SessionOut(B.Session, BlockPtr(B)^, MSC_BlockSize) <> HAL_OK then
  begin
    Finish(B, 1, botHaltOut);
    Exit;
  end;
  Dec(B.Residue, MSC_BlockSize);
  B.Offset := 0;
  if B.Session.Plan.Bytes = 0 then Finish(B, 0, botHaltOut);
end;

function BotNextIn(var B: TBot; out Data: PByte): Byte;
var N: LongWord;
begin
  Result := 0;
  Data := nil;
  if (B.Halt and botHaltIn) <> 0 then Exit;
  if B.Phase = botStatus then
  begin
    Data := @B.Status[0];
    B.Pending := SizeOf(B.Status);
  end
  else if B.Phase = botRead then
  begin
    { Cases 5 and 6. Repeated polls must not read the block twice. }
    if B.Available = 0 then
      {$if declared(TMSCReadBatch)}
      if SessionInBatch(B.Session, PBatch(BlockPtr(B))^, B.Available) <> HAL_OK then
      {$else}
      if SessionIn(B.Session, BlockPtr(B)^, B.Available) <> HAL_OK then
      {$endif}
      begin
        Finish(B, 1, botHaltIn);
        Exit;
      end;
    N := B.Available - B.Offset;
    if N > 64 then N := 64;
    Data := PByte(BlockPtr(B)) + B.Offset;
    B.Pending := Byte(N);
  end;
  Result := B.Pending;
end;

function BotAck(var B: TBot): Boolean;
begin
  Result := B.Pending <> 0;
  if not Result then Exit;
  if B.Phase = botStatus then
  begin
    B.Pending := 0;
    if B.Status[12] = 2 then Recover(B)
    else B.Phase := botIdle;
    Exit;
  end;
  Inc(B.Offset, B.Pending);
  Dec(B.Residue, B.Pending);
  B.Pending := 0;
  if B.Offset < B.Available then Exit;
  B.Available := 0;
  B.Offset := 0;
  if not SessionAck(B.Session) then begin Recover(B); Exit(False); end;
  if B.Session.Plan.Bytes = 0 then Finish(B, 0, botHaltIn);
end;
