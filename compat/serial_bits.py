"""Bounded F401 local sbit policies; unknown registers remain unsupported."""
F401_TARGETS=('STM32F401CC','STM32F401RC','STM32F401RE')
# register: (address, readable bits, writable bits)
REGISTERS={
 'USART1_CR1':(0x4001100C,frozenset((4,)),frozenset((4,))),
 'USART1_CR2':(0x40011010,frozenset((11,)),frozenset((11,))),
 'USART1_CR3':(0x40011014,frozenset((6,7)),frozenset((6,7))),
 'USART1_SR':(0x40011000,frozenset((6,)),frozenset((6,))),
 'DMA2_HISR':(0x40026404,frozenset((6,10,11,22,26,27)),frozenset()),
 'DMA2_HIFCR':(0x4002640C,frozenset(),frozenset((6,10,11,22,26,27))),
}
SUPPORT={'apcserialbits','apcreadserialbit','apcwriteserialbit','armserialbitsf401',
         'apcdma2highstatus','apcdma2highclear'}

def resolve(target,register,bit):
    if target not in F401_TARGETS:raise ValueError('SER001: Serial bit policies require STM32F401CC/RC/RE')
    if register not in REGISTERS:raise ValueError('SER001: Serial register is outside the verified set')
    address,reads,writes=REGISTERS[register]
    if type(bit) is not int or bit not in reads|writes:raise ValueError('SER002: Serial bit is outside the verified set')
    return address

def render_serial_unit(target):
    if target not in F401_TARGETS:raise ValueError('SER001: Serial bit policies require STM32F401CC/RC/RE')
    return f'''unit APCSerialBits;
{{$mode objfpc}}{{$H-}}{{$R-}}{{$Q-}}
interface
{{$ifndef FPC_MCU_{target}}}{{$fatal APCSerialBits target mismatch}}{{$endif}}
var
  {{ Numeric absolute references are volatile in the pinned ARM compiler. }}
  APCDMA2HighStatus: LongWord absolute $40026404;
  APCDMA2HighClear: LongWord absolute $4002640C;
function APCReadSerialBit(Address,BitIndex:LongWord):LongWord;
procedure APCWriteSerialBit(Address,BitIndex,Value:LongWord);
implementation
uses ArmSerialBitsF401;
function APCReadSerialBit(Address,BitIndex:LongWord):LongWord;
begin
  if not SerialBitRead(Address,BitIndex,Result) then Halt(207);
end;
procedure APCWriteSerialBit(Address,BitIndex,Value:LongWord);
begin
  {{ Legacy sbit integer assignment takes the low bit, as the GPIO adapter. }}
  if not SerialBitWrite(Address,BitIndex,Value and 1) then Halt(207);
end;
end.
'''.replace('\n','\r\n')
