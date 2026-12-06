unit MikroCompat;
{$mode objfpc}{$H-}
interface

{ Integer-only mikroPascal byte extraction; FPC Hi(LongWord) differs. }
function MikroLo32(Value: LongWord): Byte; inline;
function MikroHi32(Value: LongWord): Byte; inline;
function MikroHigher32(Value: LongWord): Byte; inline;
function MikroHighest32(Value: LongWord): Byte; inline;

implementation

function MikroLo32(Value: LongWord): Byte;
begin Result := Byte(Value and $FF); end;
function MikroHi32(Value: LongWord): Byte;
begin Result := Byte((Value shr 8) and $FF); end;
function MikroHigher32(Value: LongWord): Byte;
begin Result := Byte((Value shr 16) and $FF); end;
function MikroHighest32(Value: LongWord): Byte;
begin Result := Byte((Value shr 24) and $FF); end;

end.
