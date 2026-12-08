"""FPC 3.2.2 Thumb stack high-water accounting (GPL-2.0-or-later)."""
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def patch_procinfo(text):
    text=text.replace('The early estimate is only an incoming-stack-parameter anchor.',
                      'Use actual allocation, including spills, rather than the early estimate.')
    old='''        if GenerateThumbCode or (pi_estimatestacksize in flags) then
          result:=stackframesize
        else'''
    new='''        { Thumb locals and spills are allocated before prologue emission.
          Use actual allocation, including spills, rather than the early estimate. }
        if GenerateThumbCode then
          result:=Align(tg.direction*tg.lasttemp,max(current_settings.alignment.localalignmin,4))
        else if (pi_estimatestacksize in flags) then
          result:=stackframesize
        else'''
    if new not in text:
        assert text.count(old)==1
        text=text.replace(old,new)
    return text

def patch_codegen(text):
    split=text.index('    procedure tthumbcgarm.init_register_allocators;')
    prefix,text=text[:split],text[split:]
    split=text.index('     procedure tthumbcgarm.a_load_ref_reg(')
    text,suffix=text[:split],text[split:]
    if '{ Thumb incoming arguments use a preserved entry-SP anchor. }' in text:return prefix+text+suffix
    old='''        if assigned(current_procinfo) and (current_procinfo.framepointer=NR_R7) then'''
    new='''        { Thumb incoming arguments use a preserved entry-SP anchor. }
        if assigned(current_procinfo) and
           ((current_procinfo.framepointer=NR_R7) or
            (not(po_nostackframe in current_procinfo.procdef.procoptions) and
             current_procinfo.procdef.stack_tainting_parameter(calleeside))) then'''
    assert text.count(old)==1;text=text.replace(old,new)
    needle='''            { safely estimate stack size }'''
    assert text.count(needle)==1
    text=text.replace(needle,'''            if stack_parameters then
              include(regs,RS_R7);

'''+needle)
    needle='''            stackmisalignment:=registerarea mod current_settings.alignment.localalignmax;'''
    assert text.count(needle)==2
    text=text.replace(needle,'''            if stack_parameters then
              list.concat(taicpu.op_reg_reg_const(A_ADD,NR_R7,NR_STACK_POINTER_REG,registerarea));

'''+needle,1)
    start=text.index('''                { do we access stack parameters?''')
    end=text.index('''                if localsize<508 then''',start)
    text=text[:start]+'''                localsize:=align(localsize+stackmisalignment,current_settings.alignment.localalignmax)-stackmisalignment;

'''+text[end:]
    needle='''            include(regs,RS_R15);'''
    assert text.count(needle)==1
    text=text.replace(needle,needle+'''
            if stack_parameters then
              include(regs,RS_R7);''')
    old='''            if stack_parameters then
              localsize:=tcpuprocinfo(current_procinfo).stackframesize-registerarea
            else
              localsize:=align(localsize+stackmisalignment,current_settings.alignment.localalignmax)-stackmisalignment;'''
    assert text.count(old)==1
    text=text.replace(old,'''            localsize:=align(localsize+stackmisalignment,current_settings.alignment.localalignmax)-stackmisalignment;''')
    return prefix+text+suffix

def patch_parameters(text):
    if '{ Thumb stack arguments are relative to entry SP held in R7. }' in text:return text
    old='''        if (side=calleeside) and (GenerateThumbCode or (pi_estimatestacksize in current_procinfo.flags)) then'''
    new='''        if (side=calleeside) and not(GenerateThumbCode) and
           (pi_estimatestacksize in current_procinfo.flags) then'''
    assert text.count(old)==1;text=text.replace(old,new)
    old='''                         paraloc^.reference.index:=current_procinfo.framepointer;
                         if current_procinfo.framepointer=NR_FRAME_POINTER_REG then'''
    new='''                         { Thumb stack arguments are relative to entry SP held in R7. }
                         if GenerateThumbCode and not(po_nostackframe in p.procoptions) then
                           paraloc^.reference.index:=NR_R7
                         else
                           paraloc^.reference.index:=current_procinfo.framepointer;
                         if not(GenerateThumbCode) and
                            (current_procinfo.framepointer=NR_FRAME_POINTER_REG) then'''
    assert text.count(old)==1;text=text.replace(old,new)
    return text

def patch_index(text):
    old='''            if tmpreg1<>NR_NO then
              begin
                tmpreg2:=getintregister(list,OS_ADDR);
                a_op_const_reg_reg(list,OP_ADD,OS_ADDR,ref.offset,tmpreg1,tmpreg2);
                tmpreg1:=tmpreg2;
              end
            else
              begin
                tmpreg1:=getintregister(list,OS_ADDR);
                a_op_const_reg_reg(list,OP_ADD,OS_ADDR,ref.offset,ref.base,tmpreg1);
                ref.base:=tmpreg1;
              end;
            ref.offset:=0;'''
    new='''            { Keep the adjusted base in the actual memory reference.
              A copied SP/index temporary must not lose the constant offset. }
            tmpreg1:=getintregister(list,OS_ADDR);
            a_op_const_reg_reg(list,OP_ADD,OS_ADDR,ref.offset,ref.base,tmpreg1);
            ref.base:=tmpreg1;
            ref.offset:=0;'''
    if new not in text:
        assert text.count(old)==1
        text=text.replace(old,new)
    return text

def patch_arm_codegen(text):
    return patch_index(patch_codegen(text))

def main():
    for filename,patch in [('cpupi.pas',patch_procinfo),('cgcpu.pas',patch_arm_codegen),('cpupara.pas',patch_parameters)]:
        path=ROOT/'source/compiler/arm'/filename
        before=path.read_text();after=patch(before)
        assert patch(after)==after
        if before!=after:path.write_text(after)
    print('Thumb frames use allocated high-water mark and preserved R7 entry-SP anchor for incoming stack arguments.')
if __name__=='__main__':main()
