program RegressionProbe;
{$mode objfpc}{$H-}{$R-}{$Q-}

var
  Narrow: Word; public name 'narrow_result';
  Delta: LongWord; public name 'delta_result';
  Seconds: Single; public name 'seconds_result';

function ReadRegisterNarrow: Word;
begin
  Result := Word(Read32($40021034));
end;

function ElapsedSeconds(Current, Previous: LongWord): Single;
var Elapsed: LongWord;
begin
  Elapsed := Current - Previous;
  Result := Elapsed / 400000000.0;
end;

procedure ProbeDone;
begin
  Write32($40021080, $600D0002); { Emulator marker only. }
end;

begin
  Narrow := ReadRegisterNarrow;
  Delta := LongWord($00000100) - LongWord($FFFFFF00);
  Seconds := ElapsedSeconds($001D0900, $FFE00000);
  ProbeDone;
  while True do;
end.
