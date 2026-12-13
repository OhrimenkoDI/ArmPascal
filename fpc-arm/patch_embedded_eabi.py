"""Use AAPCS32 public stack alignment for explicit ARM embedded EABI builds."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def patch_options(text):
    anchor = '  UpdateAlignment(init_settings.alignment,target_info.alignment);'
    addition = '''  { ARM embedded's default ABI retains its historical four-byte stack.
    Explicit EABI needs eight-byte stack alignment at C call boundaries. }
  if (target_info.system=system_arm_embedded) and (target_info.abi=abi_eabi) then
    begin
      target_info.stackalign:=8;
      target_info.alignment.localalignmax:=8;
    end;
'''
    if addition not in text:
        assert text.count(anchor) == 1
        text = text.replace(anchor, addition + anchor)
    return text


def patch_parameters(text):
    anchor = '             hp.paraloc[side].size:=paracgsize;'
    addition = '''             { AAPCS32 B.2 extends integral arguments to one word. }
             if (target_info.system=system_arm_embedded) and
                (target_info.abi=abi_eabi) and (side=callerside) and
                (p.proccalloption in cdecl_pocalls) and
                (paradef.typ=orddef) and (paracgsize in [OS_8,OS_S8,OS_16,OS_S16]) then
               begin
                 if paracgsize in [OS_S8,OS_S16] then
                   paradef:=s32inttype
                 else
                   paradef:=u32inttype;
                 paracgsize:=def_cgsize(paradef);
                 paralen:=sizeof(aint);
               end;

'''
    if addition not in text:
        assert text.count(anchor) == 1
        text = text.replace(anchor, addition + anchor)
    return text


def patch_constants(text):
    anchor = '''               a_load_const_ref(list,size,a,ref);
            end;
          else
            internalerror(2002081101);'''
    replacement = '''               { Use the extended EABI slot even for a literal argument. }
               if (target_info.system=system_arm_embedded) and (target_info.abi=abi_eabi) and
                  (size in [OS_8,OS_S8,OS_16,OS_S16]) and
                  (paraloc.location^.size in [OS_32,OS_S32]) then
                 a_load_const_ref(list,paraloc.location^.size,a,ref)
               else
                 a_load_const_ref(list,size,a,ref);
            end;
          else
            internalerror(2002081101);'''
    if replacement not in text:
        assert text.count(anchor) == 1
        text = text.replace(anchor, replacement)
    return text


if __name__ == '__main__':
    for name, patch in [('options.pas', patch_options), ('arm/cpupara.pas', patch_parameters),
                        ('arm/cgcpu.pas', patch_constants)]:
        path = ROOT / 'source/compiler' / name
        before = path.read_text()
        after = patch(before)
        if before != after:
            path.write_text(after)
