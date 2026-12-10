"""Bounded GPIO access generator; source sbit lowering is a separate step.

Only IDR/ODR of the ports listed by each target and bits 0..15 are included. No generic register RMW:
W1C/read-sensitive peripherals need their own verified policies.
"""
from dataclasses import dataclass
from .targets import get_target


H7_PORTS = {'STM32H743VI': 'ABCDEFGHIJK', 'STM32H723ZG': 'ABCDEFGHJK'}


@dataclass(frozen=True)
class GPIOProfile:
    target: str
    unit: str
    port_a: int
    bit_band: bool

    @property
    def registers(self):
        ports = 'ABC' if self.bit_band else 'AB'
        if self.target == 'STM32F767ZI':
            ports = 'ABCDEFG'
        elif self.target in H7_PORTS:
            ports = H7_PORTS[self.target]
        return {f'GPIO{port}_{kind}':self.port_a+(ord(port)-ord('A'))*0x400+delta
                for port in ports
                for kind,delta in [('IDR',0x10),('ODR',0x14)]}

    def resolve(self,name,bit,*,write=False):
        name=name.upper()
        if name not in self.registers:raise ValueError('GPIO001: Register is outside the verified GPIO set for this target')
        if isinstance(bit,bool) or not isinstance(bit,int) or not 0<=bit<16:
            raise ValueError('GPIO002: GPIO bit must be an integer from 0 to 15')
        if write and not name.endswith('_ODR'):raise ValueError('GPIO003: Input register is read-only')
        address=self.registers[name]
        return 0x42000000+(address-0x40000000)*32+bit*4 if self.bit_band else address


def gpio_profile(target):
    target=get_target(target)
    if target.name == 'STM32F103RB':
        raise ValueError(f'GPIO001: GPIO bit bindings are not supported for {target.name}')
    if target.name=='STM32G030F6':base=0x50000000
    elif target.name in H7_PORTS:base=0x58020000
    else:base=0x40020000
    return GPIOProfile(target.name,target.unit,base,target.name in ('STM32F401CC','STM32F401RC','STM32F401RE','STM32F405RG','STM32F407VG'))


def render_gpio_unit(target):
    profile=gpio_profile(target);registers=profile.registers
    readable=' or '.join('RegisterAddress = $'+format(a,'08X') for a in registers.values())
    writable=' or '.join('RegisterAddress = $'+format(a,'08X') for n,a in registers.items() if n.endswith('_ODR'))
    # Parenthesize comparisons independently: Pascal AND/OR bind before '='.
    readable='('+readable.replace(' or ',') or (')+')'
    writable='('+writable.replace(' or ',') or (')+')'
    if profile.bit_band:
        # The checked GPIO registers lie in the first peripheral megabyte.
        # The LongWord shift discards the peripheral base before alias formation.
        alias = '$42000000 + (RegisterAddress shl 5) + (BitIndex shl 2)'
        reader = f'Result := PLongWord({alias})^;'
        writer = f'PLongWord({alias})^ := Value;'
    else:
        reader = 'Result := (Read32(RegisterAddress) shr BitIndex) and 1;'
        writer = '''Prior := Read32(RegisterAddress);
  Mask := LongWord(1) shl BitIndex;
  Write32(RegisterAddress, (Prior and not Mask) or ((Value and 1) shl BitIndex));'''
    text=f'''unit APCGPIO;
{{$mode objfpc}}{{$H-}}{{$R-}}{{$Q-}}
interface
{{$ifndef FPC_MCU_{profile.target}}}{{$fatal APCGPIO target mismatch}}{{$endif}}
function APCReadGPIOBit(RegisterAddress, BitIndex: LongWord): LongWord;
procedure APCWriteGPIOBit(RegisterAddress, BitIndex, Value: LongWord);
implementation
function APCReadGPIOBit(RegisterAddress, BitIndex: LongWord): LongWord;
begin
  if (BitIndex > 15) or not ({readable}) then Halt(203);
  {reader}
end;
procedure APCWriteGPIOBit(RegisterAddress, BitIndex, Value: LongWord);
var Prior, Mask: LongWord;
begin
  if (BitIndex > 15) or not ({writable}) then Halt(203);
  {writer}
end;
end.
'''
    return text.replace('\n','\r\n')
