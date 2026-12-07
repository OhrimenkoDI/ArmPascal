"""Private Pascal memcpy candidates; preserve byte/overlap/Word-count semantics."""
import json
import shutil
import subprocess
import compare_targets as native
from compare_word_format import build_variant
from compare_memory_speed import measure,SIZES
from run_memory_counts import observe,COUNTS
from run_memory_copy import semantics_expected
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS

ROOT=native.ROOT
WORK=ROOT/'build/memory-variants'
BASE_COMMIT='3aa49d5'
SIGNATURE='procedure MikroMemcpy(Destination, Source: Pointer; Count: Word);'


def variant_paths():
    base=subprocess.check_output(['git','show',BASE_COMMIT+':compat/runtime/MikroCompat.pas'],cwd=ROOT).decode('ascii').replace('\r\n','\n')
    start=base.index(SIGNATURE,base.index('implementation'))
    end=base.index('function MikroLo32(',start)
    body=base[start:end]
    assert body.count('Dec(Count)')==1 and body.count('while Count <> 0 do')==1
    wide=body.replace('var DestByte, SourceByte: PByte;','var DestByte, SourceByte: PByte;\n    Remaining: LongWord;')
    wide=wide.replace('  while Count <> 0 do','  Remaining := Count;\n  while Remaining <> 0 do').replace('Dec(Count)','Dec(Remaining)')
    repeat=wide.replace('  Remaining := Count;\n  while Remaining <> 0 do\n  begin',
                        '  Remaining := Count;\n  if Remaining = 0 then Exit;\n  repeat')
    repeat=repeat.replace('    Dec(Remaining);\n  end;','    Dec(Remaining);\n  until Remaining = 0;')
    paths={}
    for label,version in [('wide-while',wide),('wide-repeat',repeat)]:
        folder=WORK/'runtime'/label;folder.mkdir(parents=True,exist_ok=True)
        for unit in ['MikroTypes.pas','MikroStrings.pas']:
            content=subprocess.check_output(['git','show',BASE_COMMIT+':compat/runtime/'+unit],cwd=ROOT).decode('ascii').replace('\r\n','\n')
            (folder/unit).write_bytes(content.replace('\n','\r\n').encode('ascii'))
        (folder/'MikroCompat.pas').write_bytes((base[:start]+version+base[end:]).replace('\n','\r\n').encode('ascii'))
        paths[label]=folder
    return paths


def main():
    import hashlib
    baseline_bytes=subprocess.check_output(['git','show',BASE_COMMIT+':reports/memory-speed.json'],cwd=ROOT)
    baseline=json.loads(baseline_bytes)
    assert baseline['status']=='passed'
    source=ROOT/'tests/fixtures/MemoryCountProbe.mpas'
    assert native.sizes.sha(source)==baseline['probeSha256']
    semantics=ROOT/'tests/fixtures/MemorySemanticsProbe.mpas'
    paths=variant_paths()
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'baseCommit':BASE_COMMIT,'baselineSha256':hashlib.sha256(baseline_bytes).hexdigest(),
            'runtimeSha256':{k:native.sizes.sha(v/'MikroCompat.pas') for k,v in paths.items()},
            'probeSha256':native.sizes.sha(source),'semanticsProbeSha256':native.sizes.sha(semantics),
            'targets':{},'scope':'Private Pascal-only variants. Word API/count narrowing preserved; wider internal countdown cannot underflow. Same entry/return measurement as memory-speed; exact byte accesses and whole-buffer checks retained. Includes overlap/count-wrap regression and large count checks bounded by target RAM.'}
    try:
        for target in TARGETS.values():
            rows={};report['targets'][target.name]=rows
            for label,runtime in paths.items():
                versions={};rows[label]=versions
                for profile in ['debug','release']:
                    out=WORK/target.name/label/profile/'count'
                    built=build_variant(source,out,profile,target,runtime)
                    cases=[measure(out,target,count,so,do) for count in SIZES for so in range(4) for do in range(4)]
                    totals={key:sum(c[key] for c in cases) for key in ['instructions','dataReads','dataWrites','readBytes','writeBytes']}
                    totals.update(calls=len(cases),copiedBytes=sum(c['count'] for c in cases),observedStackBytes=max(c['observedStackBytes'] for c in cases))
                    boundaries=[observe(out,target,n) for n in COUNTS]
                    semantic_out=WORK/target.name/label/profile/'semantics'
                    semantic_built=build_variant(semantics,semantic_out,profile,target,runtime)
                    actual,stats=execute_target(semantic_out,semantics.stem,7,0x600D004B,target)
                    assert actual==semantics_expected()
                    versions[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                        'staticRamBytes':built['staticRamBytes'],'totals':totals,'boundaryCases':boundaries,
                        'semantics':{'values':actual,'binSha256':semantic_built['sha256']},
                        'bySizeMinMax':{str(n):{key:[min(c[key] for c in cases if c['count']==n),max(c[key] for c in cases if c['count']==n)]
                                              for key in ['instructions','dataReads','dataWrites','readBytes','writeBytes','observedStackBytes']} for n in SIZES}}
                    print(target.name,label,profile,totals,flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/memory-variants.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
