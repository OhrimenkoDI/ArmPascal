var
  B: TBot;
  Packet: array[0..63] of Byte; public name 'BotPacket';
  {$ifdef BOT_SD}
  Card: TSDCard;
  {$endif}

function Dispatch(Op, Arg: LongWord): LongWord; public name 'BotDispatch';
var
  P: PByte;
begin
  Result := 0;
  case Op of
    0:
      begin
        BotReset(B);
        {$ifdef BOT_SD}
        Card.RCA := 1;
        Card.Sectors := 1024;
        if not SDAttach(Card, Arg <> 0) then Exit(1);
        {$else}
        if MSC_Init(0, Arg <> 0) <> 0 then Exit(1);
        if MSC_Init(1, Arg <> 0) <> 0 then Exit(1);
        {$endif}
      end;
    1: Result := Ord(BotReceive(B, @Packet[0], Arg));
    2:
      begin
        Result := BotNextIn(B, P);
        if Result <> 0 then Move(P^, Packet[0], Result);
      end;
    3: Result := Ord(BotAck(B));
    4: Result := LongWord(B.Phase) or (LongWord(B.Halt) shl 8)
         or (LongWord(Ord(BotCanReceive(B))) shl 16);
    5: BotClassReset(B);
    6: BotClear(B, Arg);
    7: Result := B.Residue;
    8: Result := botMaxLun;
    else Result := $FFFFFFFF;
  end;
end;

begin
  BotReset(B);
  if Dispatch(4, 0) <> $10000 then Halt(1);
end.
