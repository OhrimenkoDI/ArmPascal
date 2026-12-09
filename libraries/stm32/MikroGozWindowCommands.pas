unit MikroGozWindowCommands;
{$mode objfpc}{$H-}{$B-}{$J-}
{$ifndef FPC_MCU_STM32F767ZI}
  {$fatal MikroGozWindowCommands requires STM32F767ZI}
{$endif}

interface

function GozWindowCommand(Buffer: Pointer; FrameLength: Byte): Byte;

implementation

type
  TCommandPrefix = string[7];
  TInputPrefix = array[0..6] of Char;
  PInputPrefix = ^TInputPrefix;

const
  NoMatch = 0;
  EchoCommand = 1;
  FirstShortCommand = 2;
  LastShortCommand = 11;
  FirstOtherCommand = 12;
  Prefixes: array[1..24] of TCommandPrefix = (
    'EHLO!',
    'GETSTS', 'GETLDP', 'GETMSG', 'RSTPRG', 'GETPRS', 'PRSTEP', 'PRGRUN', 'PRSTOP', 'GETVER', 'TMRRST',
    'GETSTB', 'SETPRG', 'PRGOTO=', 'FRCOUT=', 'STOMSK=', 'CLOMSK=', 'STOUSR=', 'CLOUSR=',
    'FRCINP=', 'STIMSK=', 'CLIMSK=', 'STIUSR=', 'CLIUSR='
  );

function GozWindowCommand(Buffer: Pointer; FrameLength: Byte): Byte;
var First, Last, Entry, Count, Index: Byte;
    Input: PInputPrefix;
begin
  Input := PInputPrefix(Buffer);
  case FrameLength of
    14: begin
      First := EchoCommand;
      Last := EchoCommand;
    end;
    15: begin
      First := FirstShortCommand;
      Last := LastShortCommand;
    end;
  else
    First := FirstOtherCommand;
    Last := High(Prefixes);
  end;
  for Entry := First to Last do begin
    Index := 0;
    Count := Length(Prefixes[Entry]);
    while (Index < Count) and (Input^[Index] = Prefixes[Entry][Index + 1]) do
      Inc(Index);
    if Index = Count then Exit(Entry);
  end;
  Result := NoMatch;
end;

end.
