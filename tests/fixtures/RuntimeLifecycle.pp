unit RuntimeLifecycle;
{$mode objfpc}{$H-}
interface
var
  Results: array[0..2] of LongWord;
  InitValue: LongWord = $12345678;
implementation
initialization
  Results[0] := Results[0] + InitValue;
finalization
  Results[2] := $600D0008;
end.
