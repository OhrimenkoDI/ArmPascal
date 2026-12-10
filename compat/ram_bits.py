"""CPU-specific checked RAM bit access, separate from peripheral registers."""
from .targets import get_target
from .absolute_ram import TARGET, storage_window


def render_ram_bits_unit(target, *, dtcm_layout=None, fpu=None):
    t=get_target(target)
    band=t.cpu=='cortex-m4'
    if band:
        # Validate admits aligned storage in SRAM before converting the address.
        # The LongWord shift discards the SRAM base from the alias calculation.
        alias = '$22000000 + (Address shl 5) + (BitIndex shl 2)'
        read = f'Result := PLongWord({alias})^;'
        write = f'PLongWord({alias})^ := Value;'
    else:
        read = 'Result := (ReadStorage(Address, Width) shr BitIndex) and 1;'
        write = '''Prior := ReadStorage(Address, Width);
  Mask := LongWord(1) shl BitIndex;
  Prior := (Prior and not Mask) or ((Value and 1) shl BitIndex);
  case Width of
    8: Store8(Address, Prior);
    16: Store16(Address, Prior);
    32: Write32(Address, Prior);
  end;'''
    address_check = f'(Address < ${t.ram_base:08X}) or (Address > ${t.stack_top:08X} - (Width shr 3))'
    if t.name == TARGET:
        start, end = storage_window(dtcm_layout)
        dtcm_check = f'(Address < ${start:08X}) or (Address > ${end:08X} - (Width shr 3))'
        address_check = f'({address_check}) and ({dtcm_check})'
    range_signature = ''
    range_implementation = ''
    if t.name == TARGET and dtcm_layout == 'aero15t':
        masked_signature = 'function APCTwoMaskedWordsZero(FirstAddress, SecondAddress, Mask: LongWord): LongWord;\n'
        range_signature += masked_signature
        range_implementation += masked_signature+'''begin
  Result := Ord(Read32(FirstAddress) = 0);
  Result := Result and Ord((Read32(SecondAddress) and Mask) = 0);
end;
'''
        signed_signature = 'function APCInt32Outside(Address: LongWord; Lower, Upper: LongInt): LongWord;\n'
        range_signature += signed_signature
        range_implementation += signed_signature+'''begin
  Result := Ord(LongInt(Read32(Address)) < Lower);
  Result := Result or Ord(LongInt(Read32(Address)) > Upper);
end;
'''
        if fpu == 'VFPV3_D16':
            real_signature = 'function APCReal32Outside(Address, LowerBits, UpperBits: LongWord): LongWord;\n'
            range_signature += real_signature
            range_implementation += real_signature+'''assembler; nostackframe;
asm
  vmov s0, r1
  vldr s1, [r0]
  vcmpe.f32 s1, s0
  vmrs APSR_nzcv, FPSCR
  ite lt
  movlt r3, #1
  movge r3, #0
  vmov s0, r2
  vldr s1, [r0]
  vcmpe.f32 s1, s0
  vmrs APSR_nzcv, FPSCR
  ite gt
  movgt r0, #1
  movle r0, #0
  orrs r0, r3
end;
'''
            difference_signature = 'function APCReal32AbsDifferenceAbove(Actual, Expected, LimitBits: LongWord): LongWord;\n'
            range_signature += difference_signature
            range_implementation += difference_signature+'''assembler; nostackframe;
asm
  vldr s1, [r0]
  vldr s0, [r1]
  vsub.f32 s0, s0, s1
  movs r3, #0
  vmov s1, r3
  vcmpe.f32 s0, s1
  vmrs APSR_nzcv, FPSCR
  it lt
  vneglt.f32 s0, s0
  vmov s1, r2
  vcmpe.f32 s1, s0
  vmrs APSR_nzcv, FPSCR
  ite lt
  movlt r0, #1
  movge r0, #0
end;
'''
            greater_signature = 'function APCReal32Greater(Address, LimitBits: LongWord): LongWord;\n'
            range_signature += greater_signature
            range_implementation += greater_signature+'''assembler; nostackframe;
asm
  vldr s1, [r0]
  vmov s0, r1
  vcmpe.f32 s1, s0
  vmrs APSR_nzcv, FPSCR
  ite gt
  movgt r0, #1
  movle r0, #0
end;
'''
    text=f'''unit APCRAMBits;
{{$mode objfpc}}{{$H-}}{{$R-}}{{$Q-}}
interface
{{$ifndef FPC_MCU_{t.linker_device}}}{{$fatal APCRAMBits target mismatch}}{{$endif}}
function APCReadRAMBit(Address, Width, BitIndex: LongWord): LongWord;
procedure APCWriteRAMBit(Address, Width, BitIndex, Value: LongWord);
{range_signature}implementation
function Load8(Address: LongWord): LongWord; assembler; nostackframe;
asm ldrb r0, [r0] end;
function Load16(Address: LongWord): LongWord; assembler; nostackframe;
asm ldrh r0, [r0] end;
procedure Store8(Address, Value: LongWord); assembler; nostackframe;
asm strb r1, [r0] end;
procedure Store16(Address, Value: LongWord); assembler; nostackframe;
asm strh r1, [r0] end;
procedure Validate(Address, Width, BitIndex: LongWord);
begin
  if ((Width <> 8) and (Width <> 16) and (Width <> 32)) then Halt(204);
  if BitIndex >= Width then Halt(204);
  if {address_check} then Halt(204);
  if (Address and ((Width shr 3) - 1)) <> 0 then Halt(204);
end;
function ReadStorage(Address, Width: LongWord): LongWord;
begin
  case Width of
    8: Result := Load8(Address);
    16: Result := Load16(Address);
    32: Result := Read32(Address);
  else Result := 0;
  end;
end;
function APCReadRAMBit(Address, Width, BitIndex: LongWord): LongWord;
begin
  Validate(Address, Width, BitIndex);
  {read}
end;
procedure APCWriteRAMBit(Address, Width, BitIndex, Value: LongWord);
var Prior, Mask: LongWord;
begin
  Validate(Address, Width, BitIndex);
  {write}
end;
{range_implementation}end.
'''
    return text.replace('\n','\r\n')
