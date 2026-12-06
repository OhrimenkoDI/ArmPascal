"""Probe actual mikroPascal predefined CPU/core flags using stock device profiles."""
import json
from pathlib import Path
import struct
import sys

import compare_targets as native
from emulator_version import engine_info
from compat.targets import TARGETS
from compat.device_flags import predefined_flags
from compat.preprocessor import flags_from_pld
from arm_emulator import execute_target
import apc
from unicorn import Uc,UC_ARCH_ARM,UC_MODE_THUMB,UC_MODE_MCLASS,UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP,UC_ARM_REG_XPSR

ROOT=native.ROOT
WORK=ROOT/'build/device-flags'
FLAGS=['ARM','ARM_M0','ARM_M3','ARM_M4','ARM_M7','HW_DEBUG','STM32',
       'STM32F0XX','STM32F1XX','STM32F4XX','STM32F7XX','STM32G0XX','STM32H7XX',
       *TARGETS,'STM32G030F6_Experimental','ProjectFlag']
MARKER=0x600D0023


def native_values(out,built,target,compiler):
    config=native.machine(target,compiler)
    cpu=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS);cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:cpu.mem_map(base,size)
    data=(out/'DeviceFlagProbe.bin').read_bytes();cpu.mem_write(config['flashBase'],data)
    sp,reset=struct.unpack('<II',data[:8]);cpu.reg_write(UC_ARM_REG_SP,sp);cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
    address=next(s['address'] for s in built['symbols'] if s['name']=='_Results')
    done=[]
    def hook(uc,a,p,n,v,u):
        if p==address+len(FLAGS)*4 and v==MARKER:done.append(True);uc.emu_stop()
    cpu.hook_add(UC_HOOK_MEM_WRITE,hook)
    cpu.emu_start(reset,0,count=2000000)
    assert done,'Native flag probe did not finish'
    return list(struct.unpack('<'+str(len(FLAGS))+'I',cpu.mem_read(address,len(FLAGS)*4)))


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    source=WORK/'inputs/DeviceFlagProbe.mpas';source.parent.mkdir(parents=True,exist_ok=True)
    text=f'program DeviceFlagProbe;\nvar Results: array[0..{len(FLAGS)}] of dword;\nbegin\n'
    for i,flag in enumerate(FLAGS):
        text+=f'{{$IFDEF {flag}}}Results[{i}]:=1;{{$ELSE}}Results[{i}]:=0;{{$ENDIF}}\n'
    text+=f'Results[{len(FLAGS)}]:=0x{MARKER:08X};\nwhile True do;end.\n'
    source.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    pld=source.parent/'flags.pld';pld.write_bytes(b'ProjectFlag\r\n')
    report={'status':'running','hardwareTested':False,'flags':FLAGS,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'pldSha256':native.sizes.sha(pld),'targets':{}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[pld])
            values=native_values(out,built,target,compiler)
            assert values[-1]==1,('Native PLD input was not applied',values)
            report['targets'][target.name]={'nativeValues':values,'defined':[n for n,v in zip(FLAGS,values) if v],
                                           'nativeBinSha256':built['sha256'],'nativeInputs':built['inputHashes']}
            expected=[int(flag.lower() in predefined_flags(target.name)|{'projectflag'}) for flag in FLAGS]
            assert values==expected,(target.name,values,expected)
            row=report['targets'][target.name];row['profiles']={}
            for profile in ['debug','release']:
                result_out=WORK/'compatible'/target.name/profile
                result=apc.build(source,[],result_out,profile,target=target.name,defines_files=[pld])
                actual,stats=execute_target(result_out,'DeviceFlagProbe',len(FLAGS),MARKER,target)
                assert actual==values,(target.name,profile,actual,values)
                row['profiles'][profile]={'values':actual,'binSha256':result['sha256'],
                                          'predefinedFlags':result['preprocessing']['predefinedFlags']}
            print(target.name,report['targets'][target.name]['defined'],flush=True)
        # Actual PLD input syntax, independently of source-level DEFINE handling.
        report['pldSyntax']={}
        target=TARGETS['STM32G030F6'];native.WORK=WORK/'pld-syntax';compiler=native.prepare_native(target)
        for label,raw,expected in [
            ('lower',b'projectflag\r\n',1),('mixed',b'pRoJeCtFlAg\r\n',1),
            ('inline',b'ProjectFlag // shared\r\n',0),
            ('full_comment',b'// comment\r\nProjectFlag\r\n',1),
            ('leading',b' ProjectFlag\r\n',1),('trailing',b'ProjectFlag \r\n',1),
            ('tab',b'\tProjectFlag\r\n',1)]:
            pld.write_bytes(raw);out,built=native.build_native(compiler,target,source,[pld])
            value=native_values(out,built,target,compiler)[-1]
            assert value==expected,(label,value)
            if label=='inline':
                try:flags_from_pld(raw.decode())
                except ValueError as exc:assert 'PP002' in str(exc)
                else:raise AssertionError('Inline PLD comment silently changed native flag semantics')
                compatible='rejected PP002; native silently leaves flag undefined'
            else:
                assert 'projectflag' in flags_from_pld(raw.decode());compatible='matched'
            report['pldSyntax'][label]={'ascii':raw.decode(),'nativeFlag':value,'compatible':compatible,'nativeBinSha256':built['sha256']}
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/device-flag-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
