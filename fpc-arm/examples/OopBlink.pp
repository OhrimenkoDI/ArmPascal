program OopBlink;
{$mode objfpc}{$H-}{$R-}{$Q-}
{ STM32G030 is automatically loaded by -WpSTM32G030F6. }

type
  TCounter = object
  private
    FValue: LongWord;
  public
    constructor Init;
    procedure Step; virtual;
    function Value: LongWord;
  end;
  TDoubleCounter = object(TCounter)
    procedure Step; virtual;
  end;
  PCounter = ^TCounter;

  TLed = object
  private
    FIsOn: Boolean;
  public
    procedure Init;
    procedure Toggle;
  end;
  TBlinker = object(TLed)
  private
    FLast: LongWord;
    FPeriod: LongWord;
  public
    procedure Start(PeriodMs, NowMs: LongWord);
    procedure Update(NowMs: LongWord);
  end;

var
  Led: TBlinker;
  Counter: TDoubleCounter;
  Base: PCounter;
  InitSentinel: LongWord = $12345678;
  ZeroSentinel: LongWord;
  SelfTestResult: LongWord; public name 'self_test_result';

constructor TCounter.Init;
begin
  FValue := 0;
end;

procedure TCounter.Step;
begin
  Inc(FValue);
end;

function TCounter.Value: LongWord;
begin
  Result := FValue;
end;

procedure TDoubleCounter.Step;
begin
  inherited Step;
  inherited Step;
end;

procedure TLed.Init;
begin
  FIsOn := False;
  Write32(GPIOA_BSRR, $10);
end;

procedure TLed.Toggle;
begin
  FIsOn := not FIsOn;
  if FIsOn then Write32(GPIOA_BSRR, $00100000)
  else Write32(GPIOA_BSRR, $10);
end;

procedure TBlinker.Start(PeriodMs, NowMs: LongWord);
begin
  Init;
  FPeriod := PeriodMs;
  FLast := NowMs;
end;

procedure TBlinker.Update(NowMs: LongWord);
begin
  if LongWord(NowMs - FLast) >= FPeriod then
  begin
    FLast := NowMs;
    Toggle;
  end;
end;

procedure SelfTestDone; public name 'self_test_done';
begin
  asm nop end;
end;

begin
  Counter.Init;
  Base := @Counter;
  Base^.Step; { Dynamic dispatch through base type must call derived Step. }
  if (Counter.Value = 2) and (InitSentinel = $12345678) and (ZeroSentinel = 0)
  then SelfTestResult := $600D0300
  else SelfTestResult := $BAD00300;
  SelfTestDone;
  BoardInit;
  Led.Start(500, Millis);
  while True do Led.Update(Millis);
end.
