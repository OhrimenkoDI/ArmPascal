program RuntimeProbe;
{$mode objfpc}{$H-}{$R-}{$Q-}
{$M 1024,2048,2048}
uses heapmgr;
type
  TBase = class
    Value: LongInt;
    constructor Create(AValue: LongInt);
    function Calculate: LongInt; virtual;
    destructor Destroy; override;
  end;
  TChild = class(TBase)
    function Calculate: LongInt; override;
  end;
var
  Results: array[0..9] of LongWord;
  Item: TBase;
  Destroyed: LongWord;
  Text, CopyText: AnsiString;
  Values: array of LongWord;

constructor TBase.Create(AValue: LongInt);
begin inherited Create; Value := AValue; end;
function TBase.Calculate: LongInt;
begin Result := Value; end;
function TChild.Calculate: LongInt;
begin Result := inherited Calculate * 2; end;
destructor TBase.Destroy;
begin Inc(Destroyed); inherited Destroy; end;

begin
  Item := TChild.Create(21);
  Results[0] := Item.Calculate;
  Item.Free;
  Results[1] := Destroyed;
  try
    try raise TChild.Create(7);
    finally Results[2] := 123; end;
  except
    on Error: TBase do Results[3] := Error.Calculate;
  end;
  Results[4] := Destroyed;
  Text := 'ARM';
  CopyText := Text;
  Text := Text + ' Pascal';
  Results[5] := Length(Text);
  Results[6] := Length(CopyText);
  SetLength(Values,4);
  Values[3] := 99;
  Results[7] := Values[3];
  SetLength(Values,0);
  Text := ''; CopyText := '';
  {$ifdef FPC_HAS_FEATURE_RESOURCES} Results[8] := 1;
  {$else} Results[8] := 0; {$endif}
  Results[9] := $600D0007;
  while True do;
end.
