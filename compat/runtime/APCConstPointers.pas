unit APCConstPointers;
{$mode objfpc}{$H-}{$R-}{$Q-}{$modeswitch advancedrecords}
interface
{ A readonly view, not a proof of Flash provenance. The address itself is
  mutable. No implicit conversion back to ordinary writable pointers. }
type TAPCConstCharPointer=record
private
  FAddress:Pointer;
public
  function ReadValue:AnsiChar;inline;
end;
function APCMakeConstCharPointer(Address:Pointer):TAPCConstCharPointer;inline;
operator := (Address:Pointer) Value:TAPCConstCharPointer;inline;
function APCConstCharAddress(const Value:TAPCConstCharPointer):PtrUInt;inline;
procedure APCIncConstCharPointer(var Value:TAPCConstCharPointer);inline;
procedure APCDecConstCharPointer(var Value:TAPCConstCharPointer);inline;
implementation
function APCMakeConstCharPointer(Address:Pointer):TAPCConstCharPointer;
begin Result.FAddress:=Address;end;
operator := (Address:Pointer) Value:TAPCConstCharPointer;
begin Value.FAddress:=Address;end;
function TAPCConstCharPointer.ReadValue:AnsiChar;
begin Result:=PAnsiChar(FAddress)^;end;
function APCConstCharAddress(const Value:TAPCConstCharPointer):PtrUInt;
begin Result:=PtrUInt(Value.FAddress);end;
procedure APCIncConstCharPointer(var Value:TAPCConstCharPointer);
begin Value.FAddress:=Pointer(PtrUInt(Value.FAddress)+1);end;
procedure APCDecConstCharPointer(var Value:TAPCConstCharPointer);
begin Value.FAddress:=Pointer(PtrUInt(Value.FAddress)-1);end;
end.
