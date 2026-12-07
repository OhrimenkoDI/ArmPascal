"""Independent local/value/VAR RAM-bit investigation, not production lowering.

Native sources keep selectors. Explicit FPC controls call the existing checked
RAM helper. No original project or snapshot is edited. Native failures and
differences are observations, never silently accepted as the language contract.
"""
import json
import re
import struct
from pathlib import Path
import compare_targets as native
from compat.targets import TARGETS
from compat.ram_bits import render_ram_bits_unit
from compat.rtl import ensure_compact_rtl
from compat.armbuild import build as build_arm
from emulator_version import engine_info
import apc
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
    UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_CODE, UC_MEM_READ,
    UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_ARM_REG_PC

ROOT=native.ROOT
WORK=ROOT/'build/ram-scope-investigation'
MARKER=0x600D0084
PAYLOADS=[0,1,2,3,128,255,254,127]
KINDS={'byte':(8,False), 'word':(16,False), 'integer':(16,True),
       'dword':(32,False), 'longint':(32,True)}


def prepare(kind, storage):
    width,signed=KINDS[kind]
    initial={8:0xa5,16:0xa55a,32:0xa55a5aa5}[width]
    initial_literal=initial-(1<<width) if signed else initial
    def widen(value):
        return (value-(1<<width) if signed and value&(1<<(width-1)) else value)&0xffffffff
    expected=[]
    for payload in PAYLOADS:
        after_low=(initial&~1)|(payload&1)
        after_high=after_low^(1<<(width-1))
        after_call=after_high^1
        expected += [initial&1,initial>>(width-1),widen(after_low),widen(after_high),
                     widen(after_call),after_call&1,after_call>>(width-1),
                     *[0x1200+i for i in range(16)],
                     17,widen(after_call if storage=='var' else initial),23,0x76543210]
    header=('procedure Probe(Payload:byte);' if storage=='local' else
            f'procedure Probe({"var " if storage=="var" else ""}V:{kind};Payload:byte);')
    local=f'V:{kind};' if storage=='local' else ''
    init=f'V:={initial_literal};' if storage=='local' else ''
    lines=[
        'program NativeScopeProbe;',
        f'var Results:array[0..{len(expected)}]of dword;ResultIndex:word;',
        f'    Buffer:array[0..2]of {kind};V:dword;',
        'procedure Save(Value:dword);begin Results[ResultIndex]:=Value;Inc(ResultIndex);end;',
        f'procedure Flip(var V:{kind});begin V.0:=not V.0;end;',header,
        f'var {local} Pad:array[0..15]of word;I:word;',
        'begin',init,
        '  for I:=0 to 15 do Pad[I]:=$1200+I;',
        f'  Save(V.0);Save(V.{width-1});',
        '  V.0:=Payload;Save(V);',
        f'  V.{width-1}:=not V.{width-1};Save(V);',
        '  Flip(V);',
        f'  Save(V);Save(V.0);Save(V.{width-1});',
        '  for I:=0 to 15 do Save(Pad[I]);',
        'end;',
        'begin ResultIndex:=0;V:=$76543210;']
    for payload in PAYLOADS:
        lines += [f'Buffer[0]:=17;Buffer[1]:={initial_literal};Buffer[2]:=23;',
                  f'Probe({"" if storage=="local" else "Buffer[1],"}{payload});',
                  'Save(Buffer[0]);Save(Buffer[1]);Save(Buffer[2]);Save(V);']
    lines += [f'Results[{len(expected)}]:=${MARKER:X};while true do;end.']
    native_text='\n'.join(lines)+'\n'
    # Exact fixture-specific translation, intentionally not a language parser.
    control=native_text.replace('program NativeScopeProbe;',
        'program ExplicitScopeProbe;{$mode objfpc}{$R-}{$Q-} uses APCRAMBits;')
    control=re.sub(r'\binteger\b','SmallInt',control)
    def read(m):
        return f'APCReadRAMBit(System.LongWord(@V),{width},{m[1]})'
    def write(m):
        rhs=re.sub(r'not V\.(\d+)',lambda n:'('+read(n)+' xor 1)',m[2])
        return f'APCWriteRAMBit(System.LongWord(@V),{width},{m[1]},{rhs});'
    control=re.sub(r'V\.(\d+):=([^;]+);',write,control)
    control=re.sub(r'V\.(\d+)',read,control)
    assert not re.search(r'V\.\d',control)
    folder=WORK/'inputs'/kind/storage;folder.mkdir(parents=True,exist_ok=True)
    paths=[]
    for name,text in [('NativeScopeProbe.mpas',native_text),('ExplicitScopeProbe.pp',control),
                      ('APCRAMBits.pas','')]:
        p=folder/name
        # Native M7 Defs reserve the short name V. Keep the deliberate shadowing
        # but use a fixture-owned name for both compilers on every CPU.
        if text:p.write_bytes(re.sub(r'\bV\b','ScopedValue',text).replace('\n','\r\n').encode('ascii'))
        paths.append(p)
    return paths,expected


def observe(out,built,target,compiler,fpc,count):
    config=native.machine(target,None if fpc else compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    for base,size in config['ramRegions']:cpu.mem_write(base,b'\xa5'*size)
    band=target.cpu=='cortex-m4'
    if band:cpu.mem_map(0x22000000,0x2000000)
    name='ExplicitScopeProbe' if fpc else 'NativeScopeProbe'
    image=(out/(name+'.bin')).read_bytes();cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],(len(image)+4095)//4096*4096,UC_PROT_READ|UC_PROT_EXEC)
    if fpc:
        symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
        result=next(v for k,v in symbols.items() if k.endswith('_$$_RESULTS'))
    else:result=next(s['address'] for s in built['symbols'] if s['name']=='_Results')
    sp,reset=struct.unpack('<II',image[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    state={'done':False,'instructions':0,'minimumSp':sp,'aliasReads':0,'aliasWrites':0,'unalignedAccesses':0,'unalignedExamples':[]}
    def code(uc,pc,size,user):
        state['instructions']+=1;state['minimumSp']=min(state['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
    def memory(uc,access,address,size,value,user):
        read=access==UC_MEM_READ
        if size in (2,4) and address%size:
            state['unalignedAccesses']+=1
            if len(state['unalignedExamples'])<8:
                state['unalignedExamples'].append(dict(pc=uc.reg_read(UC_ARM_REG_PC),address=address,size=size,read=read))
        if band and 0x22000000<=address<0x24000000:
            assert address%4==0 and size in (1,2,4)
            offset=address-0x22000000;original=0x20000000+(offset>>5);bit=(offset>>2)&7
            assert any(base<=original<base+length for base,length in config['ramRegions'])
            prior=uc.mem_read(original,1)[0]
            if read:
                state['aliasReads']+=1;uc.mem_write(address,((prior>>bit)&1).to_bytes(size,'little'))
            else:
                state['aliasWrites']+=1;uc.mem_write(original,bytes([(prior&~(1<<bit))|((value&1)<<bit)]))
        if not read and address==result+count*4 and value==MARKER:
            state['done']=True;uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,code);cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(reset,0,count=2000000)
    assert state.pop('done'),'Probe did not complete'
    state['observedStackBytes']=sp-state.pop('minimumSp')
    values=list(struct.unpack('<'+str(count)+'I',cpu.mem_read(result,count*4)))
    if fpc and target.cpu=='cortex-m0plus':assert state['unalignedAccesses']==0,state
    return values,state


def main():
    tracked=['tests/investigate_ram_scopes.py','tests/compare_targets.py',
             'compat/ram_bits.py','compat/armbuild.py','compat/rtl.py']
    report={'status':'running','hardwareTested':False,'productionLoweringAdded':False,
        'scope':'Program-form local/value/VAR scalars; explicit FPC controls use existing checked RAM helper. Native source takes no address of a local. No claim for interrupt entry, nested routines or full projects.',
        'emulator':engine_info(),'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{}}
    output=ROOT/'reports/ram-scope-investigation.json'
    try:
        backend=apc.backend()
        for target in TARGETS.values():
            native.WORK=WORK/'native';compiler=native.prepare_native(target)
            rows=report['targets'][target.name]={}
            for kind in KINDS:
                for storage in ('local','value','var'):
                    paths,expected=prepare(kind,storage);ns,fs,helper=paths
                    helper.write_bytes(render_ram_bits_unit(target.name).encode('ascii'))
                    row=rows[kind+'-'+storage]={'expected':expected,
                        'inputHashes':{p.name:native.sizes.sha(p) for p in paths},'builds':{}}
                    for label,options in [('native',()),('native-O5-SSA',('-O11111115','-SSA')),
                                          ('debug',None),('release',None)]:
                        fpc=options is None
                        if fpc:
                            out=WORK/target.name/kind/storage/label
                            cfg={'root':ROOT,'name':fs.stem,'source':fs,'output':out,
                                 'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
                                 'rtl':ensure_compact_rtl(backend,target.arch),'board':ROOT/'fpc-arm/board',
                                 'unitPaths':[fs.parent],'target':target.name}
                            built=build_arm(cfg,label,backend)
                        else:
                            native.WORK=WORK/'native'/kind/storage/label
                            try:out,built=native.build_native(compiler,target,ns,[],options=options)
                            except RuntimeError as exc:
                                # Keep an observed native compile failure, not a successful comparison.
                                row['builds'][label]={'status':'compile-failure','diagnostic':str(exc)}
                                continue
                        values,stats=observe(out,built,target,compiler,fpc,len(expected))
                        mismatches=[{'index':i,'actual':a,'expected':b} for i,(a,b) in enumerate(zip(values,expected)) if a!=b]
                        status='mismatch' if mismatches else 'matched'
                        if target.cpu=='cortex-m0plus' and stats['unalignedAccesses']:
                            status='invalid-M0-alignment'
                        row['builds'][label]={'status':status,
                            'mismatches':mismatches,'values':values,'execution':stats,'binSha256':built['sha256'],
                            'flashBytes':built['flashBytes' if fpc else 'flashBinBytes'],
                            'staticRamBytes':built['staticRamBytes']}
                        if not fpc:row['builds'][label]['compilerInputs']=built['inputHashes']
                        if fpc:assert not mismatches,(target.name,kind,storage,label,mismatches[:5])
                    output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
                print(target.name,kind,{s:{k:v['status'] for k,v in rows[kind+'-'+s]['builds'].items()} for s in ('local','value','var')},flush=True)
        report['status']='completed investigation'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
