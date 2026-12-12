unit flash_verify;
{$mode objfpc}

interface

type
  TFlashWord = array[0..3] of QWord;
  PFlashWord = ^TFlashWord;
  TFlashVerifyState = record
    data64: QWord;
    MemoryProgramStatus: LongWord;
  end;
  PFlashVerifyState = ^TFlashVerifyState;

procedure VerifyFlashRange(Address: PQWord; Groups: LongWord;
  FlashWord: PFlashWord; State: PFlashVerifyState); cdecl;

implementation

{$ifdef SEPARATE_DSB}
procedure DataBarrier; assembler; nostackframe; public name 'DataBarrier';
asm
  dsb
end;
{$endif}

const StatusOffset = PtrUInt(@PFlashVerifyState(nil)^.MemoryProgramStatus);
{$if StatusOffset <> 8}
  {$fatal Incorrect status field offset}
{$endif}

procedure VerifyFlashRange(Address: PQWord; Groups: LongWord;
  FlashWord: PFlashWord; State: PFlashVerifyState); cdecl; public name 'VerifyFlashRange';
var
  I: LongWord;
begin
  State^.MemoryProgramStatus := 0;
  while Groups <> 0 do
  begin
    for I := 0 to 3 do
    begin
      State^.data64 := Address^;
      Inc(Address);
      {$ifdef SEPARATE_DSB}
      DataBarrier;
      {$else}
      asm
        dsb
      end;
      {$endif}
      if State^.data64 <> FlashWord^[I] then Inc(State^.MemoryProgramStatus);
    end;
    Dec(Groups);
  end;
end;

end.
