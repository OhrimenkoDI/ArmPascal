program BoundedLengthProbe;
{$mode objfpc}{$H-}{$R-}{$Q-}
uses MikroStrings;

var
  Sample: array[0..2] of Byte;
  Baseline, Candidate: LongWord;

procedure InvalidLength;
begin
  Halt(201);
end;

function TrialLength(const Source: array of Byte): LongWord; assembler; nostackframe;
asm
  movs r2, #0
  cmp r1, #0
  blt .LLengthInvalid
.LLengthNext:
  ldrb r3, [r0, r2]
  cbz r3, .LLengthDone
  adds r2, #1
  subs r1, #1
  bpl .LLengthNext
.LLengthInvalid:
  b InvalidLength
.LLengthDone:
  mov r0, r2
end;

begin
  Baseline := MikroStringLength(Sample);
  Candidate := TrialLength(Sample);
  while true do;
end.
