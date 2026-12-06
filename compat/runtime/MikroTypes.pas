unit MikroTypes;
{$mode objfpc}{$H-}
interface

{ Explicit legacy storage types. Only imported into translated legacy modules.
  Record packing is a caller directive, not a property inherited from a unit.
  Boolean contract: canonical 0 / $FFFFFFFF values from assignments/comparisons.
  Noncanonical values injected through pointers have different NOT semantics.
  Aliases define storage; they do not reproduce all legacy expression rules. }
type
  Byte = System.Byte;
  Char = System.AnsiChar;
  Short = System.ShortInt;
  Word = System.Word;
  Integer = System.SmallInt;
  DWord = System.LongWord;
  LongInt = System.LongInt;
  Boolean = System.LongBool;
  Real = System.Single;
  Extended = System.Double;
  Int64 = System.Int64;
  UInt64 = System.QWord;

implementation
end.
