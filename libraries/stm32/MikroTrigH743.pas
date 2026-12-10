unit MikroTrigH743;
{$mode objfpc}{$H-}
{$if not defined(FPC_MCU_STM32H743VI)}
  {$fatal MikroTrigH743 requires STM32H743VI}
{$endif}

interface

{ Legacy mikroPascal argument order is X, Y. }
function Atan2(X, Y: System.Single): System.Single;

implementation

uses APCGozWindowReal;

function Atan2(X, Y: System.Single): System.Single;
begin
  Result := VectorAngle(Y, X);
end;

end.
