"""Correct Thumb-2 floating-point code generation in FPC 3.2.2."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent
CONDITION = r'(if \(current_settings\.fputype in \[fpu_vfpv3,fpu_vfpv4,fpu_vfpv3_d16,fpu_fpv4_s16\]\) and\n)( +)'
GUARD = '((current_settings.fputype<>fpu_fpv4_s16) or (tfloatdef(resultdef).floattype=s32real)) and'


def patch_immediates(source):
    def replace(match):
        prefix, indent = match.groups()
        return prefix+indent+GUARD+'\n'+indent

    updated, count = re.subn(CONDITION+r'(?=IsVFPFloatImmediate)', replace, source)
    if count not in (0, 2) or updated.count(GUARD) != 2:
        raise ValueError('Unexpected ARM real-constant generation source')
    return updated


def patch_int_to_single(source):
    original = '          (current_settings.fputype=fpu_fpv4_s16) then\n          result:=inherited first_int_to_real'
    replacement = ('          { FPv4-SP converts signed and unsigned 32-bit operands directly.\n'
                   '            Keep the RTL path for 64-bit inputs and double results. }\n'
                   '          ((current_settings.fputype=fpu_fpv4_s16) and\n'
                   '           ((tfloatdef(resultdef).floattype<>s32real) or\n'
                   '            is_64bitint(left.resultdef) or is_currency(left.resultdef))) then\n'
                   '          result:=inherited first_int_to_real')
    if source.count(original)+source.count(replacement) != 1:
        raise ValueError('Unexpected ARM integer-to-real conversion source')
    return source.replace(original, replacement)


def patch_double_moves(source):
    instructions = {
        'reg_reg': 'list,fromsize,tosize,reg1,reg2,shuffle',
        'ref_reg': 'list,fromsize,tosize,ref,reg,shuffle',
        'reg_ref': 'list,fromsize,tosize,reg,ref,shuffle',
    }
    for form, args in instructions.items():
        name = f'a_loadmm_{form}'
        header = f'    procedure tthumb2cgarm.{name}('
        assert source.count(header) == 1
        body = source.index('\n      begin\n', source.index(header))+len('\n      begin\n')
        # The Thumb-2 overrides only handle the single-precision subset.
        # The base implementation has all scalar moves and conversions.
        guard = ('        if current_settings.fputype=fpu_vfpv3_d16 then\n'
                 '          begin\n'
                 f'            inherited {name}({args});\n'
                 '            exit;\n'
                 '          end;\n')
        if not source.startswith(guard, body):
            source = source[:body]+guard+source[body:]
    return source


def patch_fpv4_copy(source):
    """Emit a bit-preserving copy for FPv4-SP Double register moves."""
    start = source.index('    procedure tthumb2cgarm.a_loadmm_reg_reg(')
    end = source.index('    procedure tthumb2cgarm.a_loadmm_ref_reg(', start)
    body = source[start:end]
    local = '        instr: taicpu;\n'
    replacement = local + '        bits: tregister64;\n'
    original = '''            //list.Concat(setoppostfix(taicpu.op_reg_reg(A_VMOV,tregister(longint(reg2)+1),tregister(longint(reg1)+1)), PF_F32));
            //list.Concat(setoppostfix(taicpu.op_reg_reg(A_VMOV,reg2,reg1), PF_F32));'''
    copy = '''            { FPv4-SP has no VMOV.F64 Dd,Dm. Both transfers via core
              registers are bitwise and expose the live range to the allocator. }
            if current_settings.fputype=fpu_fpv4_s16 then
              begin
                bits.reglo:=getintregister(list,OS_32);
                bits.reghi:=getintregister(list,OS_32);
                cg64.a_loadmm_reg_intreg64(list,OS_F64,reg1,bits);
                cg64.a_loadmm_intreg64_reg(list,OS_F64,bits,reg2);
              end;'''
    if body.count(local) != 1 or body.count(original)+body.count(copy) != 1:
        raise ValueError('Unexpected Thumb-2 double register move')
    if (replacement in body) != (copy in body):
        raise ValueError('Partial Thumb-2 double register patch')
    if original in body:
        body = body.replace(local, replacement).replace(original, copy)
    return source[:start]+body+source[end:]


def patch_thumb2_fpu(source):
    source = patch_fpv4_copy(patch_double_moves(source))
    start = source.index('    procedure tthumb2cgarm.init_register_allocators;')
    end = source.index('    procedure tthumb2cgarm.done_register_allocators;', start)
    original = ('        else if current_settings.fputype in [fpu_fpv4_s16,fpu_vfpv3_d16] then\n'
                '          rg[R_MMREGISTER]:=trgcpu.create(R_MMREGISTER,R_SUBFD,\n'
                '              [RS_D0,RS_D1,RS_D2,RS_D3,RS_D4,RS_D5,RS_D6,RS_D7,\n'
                '               RS_D8,RS_D9,RS_D10,RS_D11,RS_D12,RS_D13,RS_D14,RS_D15\n'
                '              ],first_mm_imreg,[])')
    # Thumb-2 saves the old FPA bank but has no prologue/epilogue for D8..D15.
    # Allocate only caller-saved VFP registers until that support exists.
    replacement = ('        else if current_settings.fputype in [fpu_fpv4_s16,fpu_vfpv3_d16] then\n'
                   '          rg[R_MMREGISTER]:=trgcpu.create(R_MMREGISTER,R_SUBFD,\n'
                   '              [RS_D0,RS_D1,RS_D2,RS_D3,RS_D4,RS_D5,RS_D6,RS_D7],first_mm_imreg,[])')
    body = source[start:end]
    if body.count(original)+body.count(replacement) != 1:
        raise ValueError('Unexpected Thumb-2 VFP register allocation')
    return source[:start]+body.replace(original, replacement)+source[end:]


def main():
    for file, patch in (('narmcon.pas', patch_immediates), ('narmcnv.pas', patch_int_to_single),
                        ('cgcpu.pas', patch_thumb2_fpu)):
        path = ROOT/'source/compiler/arm'/file
        original = path.read_bytes()
        newline = b'\r\n' if b'\r\n' in original else b'\n'
        source = original.decode('ascii').replace('\r\n','\n')
        updated = patch(source)
        if updated != source:
            path.write_bytes(updated.encode('ascii').replace(b'\n', newline))


if __name__ == '__main__':
    main()
