"""Natural max-4 alignment, packed records, and overlaid variant fields."""
import json
import struct
from pathlib import Path
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE,
    UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_ARM_REG_PC

ROOT=native.ROOT
WORK=ROOT/'build/record-layout-tests'
EXPECTED=[36,2,8,16,28,26,1,4,9,18,44,4,40,39,1,37,4,2,0,0xA1B23344,6,2,1,8,4,1,77,0x44,0x11,0x1122,0x33445566,0xBBCCDDEE,0x778899AA,1,0xCAFEBABE]
MARKER=0x600D0050
NATURAL=[36,2,8,16,28,44,4,40]


def observe(out,name,count,marker,target,expected_bytes=(),*,watch_symbols=(),instruction_limit=2000000):
    config=native.machine(target)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    image=(out/(name+'.bin')).read_bytes()
    cpu.mem_write(target.flash_base,image)
    cpu.mem_protect(target.flash_base,target.flash_bytes,UC_PROT_READ|UC_PROT_EXEC)
    symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
    def address(name):return next(v for k,v in symbols.items() if k.endswith('_$$_'+name.upper()))
    results=address('results')
    watched={value:key for key,value in symbols.items() if any(fragment in key for fragment in watch_symbols)}
    sp,reset=struct.unpack('<II',image[:8])
    cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    done=[]
    stats={'executedInstructions':0,'minimumSp':sp,'unalignedRamAccesses':[],
           'ramAccessWidths':{},'note':'Includes startup; instructions are not cycles or hardware time.'}
    if watch_symbols:stats['watchedCalls']={key:0 for key in watched.values()}
    def code(uc,pc,size,user):
        stats['executedInstructions']+=1
        stats['minimumSp']=min(stats['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
        if pc in watched:stats['watchedCalls'][watched[pc]]+=1
    def memory(uc,access,addr,size,value,user):
        if target.ram_base<=addr<target.ram_base+target.ram_bytes:
            key=('read' if access==UC_MEM_READ else 'write')+str(size)
            stats['ramAccessWidths'][key]=stats['ramAccessWidths'].get(key,0)+1
            if addr%min(size,4):
                stats['unalignedRamAccesses'].append({'pc':uc.reg_read(UC_ARM_REG_PC),'address':addr,'bytes':size,'access':key})
                if target.cpu=='cortex-m0plus':raise AssertionError(('ARMv6-M unaligned RAM access',stats['unalignedRamAccesses'][-1]))
        if access!=UC_MEM_READ and addr==results+count*4 and value==marker:
            done.append(True);uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=instruction_limit)
    assert done,(target.name,name,'did not finish')
    values=list(struct.unpack('<'+str(count)+'I',cpu.mem_read(results,count*4)))
    raw={}
    for variable,expected in dict(expected_bytes).items():
        actual=bytes(cpu.mem_read(address(variable),len(expected)))
        assert actual==expected,(target.name,variable,actual.hex(),expected.hex())
        raw[variable]=actual.hex()
    stats['rawRecordBytes']=raw
    stats['observedStackBytes']=sp-stats.pop('minimumSp')
    return values,stats


def main():
    source=ROOT/'tests/fixtures/RecordLayoutProbe.mpas'
    natural=ROOT/'tests/fixtures/RecordNaturalProbe.mpas'
    packed=bytearray(26)
    struct.pack_into('<H',packed,1,0x1122)
    struct.pack_into('<I',packed,4,0x33445566)
    struct.pack_into('<Q',packed,9,0x778899AABBCCDDEE)
    struct.pack_into('<d',packed,18,1.5)
    raw={'PackedValue':bytes(packed),'UnionValue':struct.pack('<I',0xA1B23344),
         'PackedTaggedValue':bytes([0,77,0x44,0x33,0x22,0x11])}
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeHashes':{p.name:native.sizes.sha(p) for p in (source,natural)},'targets':{},
            'scriptSha256':native.sizes.sha(Path(__file__)),
            'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
            'scope':'Ordinary max-4 layout compared with native. Packed and variant records are ARM Pascal extensions: independent offset/byte expectations, ARM execution and ARMv6-M unaligned-access guard. No external ABI or DMA validation.'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,natural,[])
            values=native_values(out,built,target,compiler,natural.stem,len(NATURAL),0x600D0051)
            assert values==NATURAL,(target.name,values,NATURAL)
            row={'nativeNaturalValues':values,'nativeInputs':built['inputHashes'],
                 'nativeNaturalBinSha256':built['sha256'],'nativeExtensions':{},'profiles':{}}
            report['targets'][target.name]=row
            for name,decl,diagnostic in [('Packed','packed record D:dword;end','Unknown type "packed"'),
                                         ('Variant','record case byte of 0:(D:dword);1:(W:word);end','"case"is not valid identifier')]:
                probe=WORK/(name+'Probe.mpas')
                probe.write_bytes(('program '+probe.stem+';\r\ntype TSyntaxLayout='+decl+';\r\nvar SyntaxLayoutValue:TSyntaxLayout;begin SyntaxLayoutValue.D:=0;while True do;end.\r\n').encode())
                try:native.build_native(compiler,target,probe,[])
                except RuntimeError as exc:
                    assert diagnostic in str(exc),(target.name,name,str(exc))
                    row['nativeExtensions'][name]={'supported':False,'diagnostic':diagnostic,'sourceSha256':native.sizes.sha(probe)}
                else:raise AssertionError((target.name,name,'unexpected native acceptance; revisit oracle'))
            for profile in ['debug','release']:
                normal_out=WORK/target.name/profile/'natural'
                apc.build(natural,[],normal_out,profile,target=target.name)
                normal_values,_=execute_target(normal_out,natural.stem,len(NATURAL),0x600D0051,target)
                assert normal_values==values
                out=WORK/target.name/profile
                built=apc.build(source,[],out,profile,target=target.name)
                actual,stats=observe(out,source.stem,len(EXPECTED),MARKER,target,raw)
                assert actual==EXPECTED,(target.name,profile,actual,EXPECTED)
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                                         'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,'8 native layout matches; 35 packed/variant observations per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/record-layout-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
