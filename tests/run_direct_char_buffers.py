"""Direct Char buffers, WordToStr and space-only Ltrim on six ARM profiles."""
import json
import compare_targets as native
from run_record_strings import native_values
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
from run_strings import execute
import apc

ROOT=native.ROOT
WORK=ROOT/'build/direct-char-buffer-tests'
MARKER=0x600D0037
EXPECTED=[8,2,65,0,90,70,65,71,2,72,2,4,91,93,9,49,68,0,5,32,4,49,48,90,1,48,5,54,53,0,
          3,9,3,13,0,0,90,2,52,50,19,83,13,10,0,90,7,0]


def main():
    source=ROOT/'tests/fixtures/DirectCharBufferProbe.mpas'
    units=[ROOT/'tests/fixtures/uCharBufferHelpers.mpas']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'inputs':{p.name:native.sizes.sha(p) for p in [source,*units]},'targets':{},'boundaryFailures':{},
            'scope':'Direct array[N] of char storage with guarded element operations; WordToStr width 5; Ltrim removes ASCII32 only'}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,units,libraries=['__Lib_String.emcl'])
            values,stats=native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER,include_stats=True)
            assert values==EXPECTED,(target.name,values,EXPECTED)
            row={'nativeValues':values,'nativeBinSha256':built['sha256'],'nativeInputs':built['inputHashes'],
                 'nativeFlashBytes':built['flashBinBytes'],'nativeStaticRamBytes':built['staticRamBytes'],
                 'nativeExecution':stats,'profiles':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                result=apc.build(source,units,out,profile,target=target.name)
                actual,stats=execute_target(out,source.stem,len(EXPECTED),MARKER,target)
                assert actual==values,(target.name,profile,actual,values)
                row['profiles'][profile]={'values':actual,'binSha256':result['sha256'],
                    'flashBytes':result['flashBytes'],'staticRamBytes':result['staticRamBytes'],'execution':stats}
            print(target.name,len(values),'direct Char buffer / conversion matches per profile',flush=True)
        for profile in ['debug','release']:
            for label,call in [('word_output_overflow','WordToStr(42,Target);'),('unterminated_trim','Ltrim(Target);')]:
                text=('program ConversionBoundsProbe; var Results:array[0..1]of dword; Dest:string[2]; '
                      'procedure Check(var Target:string);begin '+call+' end; begin '
                      'Dest[0]:=88;Dest[1]:=89;Dest[2]:=90; Results[0]:=123; Check(Dest); '
                      'Results[1]:=0x600D0038; while True do; end.\r\n')
                bad=WORK/'bounds-input'/label/'ConversionBoundsProbe.mpas'
                bad.parent.mkdir(parents=True,exist_ok=True);bad.write_bytes(text.encode('ascii'))
                out=WORK/'bounds'/label/profile
                apc.build(bad,[],out,profile)
                values,cpu,symbols=execute(out,'ConversionBoundsProbe',1,0x600D0038,expect_halt=True)
                assert values==[123]
                address=next(v for k,v in symbols.items() if k.endswith('_$$_DEST'))
                assert bytes(cpu.mem_read(address,3))==b'XYZ','Failed conversion changed destination'
                report['boundaryFailures'][label+'-'+profile]='Halt(201), destination preserved'
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/direct-char-buffer-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
