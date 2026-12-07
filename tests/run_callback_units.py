"""Cross-unit native callbacks, rebuilt entirely for each compiler's own ABI."""
import json
from pathlib import Path
import compare_targets as native
from investigate_callback_abi import EXPECTED, MARKER, machine_calls
from run_record_strings import native_values
from run_record_layout import observe
from emulator_version import engine_info
from compat.frontend import CompatibilityError
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/callback-unit-tests'


def prepare():
    text=(ROOT/'tests/fixtures/CallbackABI.mpas').read_text(encoding='ascii')
    types=text[text.index('type\n'):text.index('var\n')]
    variables=text[text.index('var\n'):text.index('function InitValue')]
    variables=variables.replace('  Results : array[0..16] of dword;\n','')
    functions=text[text.index('function InitValue'):text.index('\nbegin\n  Callbacks.Init')]
    # Headers contain parameter semicolons: use complete lines, not first ';'.
    prototypes='\n'.join(line for line in functions.splitlines() if line.startswith('function '))
    body=text[text.index('\nbegin\n  Callbacks.Init'):]
    body=body.replace('Results[16] := 0x600D0057;', 'Results[16] := RunHidden(@Cell);\n  Results[17] := 0x600D0057;')
    sources={
        'CallbackUnits':'program CallbackUnits;\nuses CallbackTypes, CallbackStorage, CallbackHandlers, CallbackWorker;\nvar Results:array[0..17]of dword;\n'+body,
        'CallbackTypes':'unit CallbackTypes;\n'+types+'implementation\nend.\n',
        'CallbackStorage':'unit CallbackStorage;\nuses CallbackTypes;\n'+variables+'implementation\nend.\n',
        'CallbackHandlers':'unit CallbackHandlers;\n'+prototypes+'\nimplementation\n'+functions+'end.\n',
        'CallbackWorker':'''unit CallbackWorker;
uses CallbackTypes,CallbackHandlers;
function RunHidden(p:^byte):byte;
implementation
var HiddenReady:^TReady;
function RunHidden(p:^byte):byte;
begin HiddenReady:=@ReadyValue;result:=HiddenReady^(p);end;
end.
'''}
    paths=[]
    for name,text in sources.items():
        path=WORK/'inputs'/(name+'.mpas');path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(text.replace('\n','\r\n').encode('ascii'));paths.append(path)
    return paths[0],paths[1:]


def main():
    main,units=prepare();expected=[*EXPECTED,117]
    tracked=[Path(__file__),ROOT/'tests/fixtures/CallbackABI.mpas',ROOT/'compat/callback_project.py',
        ROOT/'compat/callbacks.py',ROOT/'compat/pointers.py',ROOT/'compat/frontend.py',ROOT/'apc.py',
        ROOT/'tests/investigate_callback_abi.py',ROOT/'tests/run_record_layout.py',ROOT/'tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'scope':'Four source units; exported callback types/record fields/global code pointers, implementation USES and hidden storage. Entire source rebuilt for each ABI. No external binary bridge.',
        'sourceHashes':{str(p.relative_to(ROOT)):native.sizes.sha(p) for p in tracked},
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'inputHashes':{p.name:native.sizes.sha(p) for p in [main,*units]},
        'expected':expected,'targets':{}}
    try:
        native.WORK=WORK/'native'
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            row=report['targets'][target.name]={'profiles':{}}
            out,built=native.build_native(compiler,target,main,units)
            values=native_values(out,built,target,compiler,main.stem,len(expected),MARKER)
            assert values==expected,(target.name,'native',values)
            row['native']={'values':values,'binSha256':built['sha256'],'inputs':built['inputHashes'],
                           'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes']}
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(main,list(reversed(units)),out,profile,target=target.name)
                values,stats=observe(out,main.stem,len(expected),MARKER,target)
                assert values==expected,(target.name,profile,values)
                calls=machine_calls(out,built,target,main.stem)
                assert not stats['unalignedRamAccesses']
                row['profiles'][profile]={'values':values,'execution':stats,'calls':calls,
                    'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes']}
                # implementation USES is an extension: this mikroPascal rejects it.
                private=WORK/'implementation-inputs'/units[-1].name
                private.parent.mkdir(parents=True,exist_ok=True)
                text=units[-1].read_text(encoding='ascii').replace('uses CallbackTypes,CallbackHandlers;\n','')
                text=text.replace('implementation\n','implementation\nuses CallbackTypes,CallbackHandlers;\n')
                private.write_bytes(text.replace('\n','\r\n').encode('ascii'))
                alternate=WORK/target.name/('implementation-'+profile)
                alt=apc.build(main,[*units[:-1],private],alternate,profile,target=target.name)
                alt_values,alt_stats=observe(alternate,main.stem,len(expected),MARKER,target)
                assert alt_values==expected and not alt_stats['unalignedRamAccesses']
                row['profiles'][profile]['implementationUses']={'values':alt_values,'execution':alt_stats,
                    'sourceSha256':native.sizes.sha(private),'binSha256':alt['sha256']}
            print(target.name,'cross-unit callbacks passed: native, Debug, Release',flush=True)
        # Retain reproducible evidence for the syntax extension, in a separate
        # native build directory so successful comparison binaries are preserved.
        native.WORK=WORK/'native-implementation-rejection'
        target=TARGETS['STM32G030F6']
        compiler=native.prepare_native(target)
        try:native.build_native(compiler,target,main,[*units[:-1],private])
        except RuntimeError as exc:
            assert 'Expected "end" but "uses" found' in str(exc),str(exc)
            report['nativeImplementationUses']={'supported':False,'target':target.name,
                'sourceSha256':native.sizes.sha(private),'diagnostic':str(exc)[-1800:]}
        else:raise AssertionError('Native implementation USES accepted; revisit comparison')
        # A failed import must remove a previous success marker and retain input coordinates.
        bad=WORK/'inputs/CallbackUnitsBad.mpas'
        source=main.read_text(encoding='ascii').replace('program CallbackUnits;','program CallbackUnitsBad;')
        source=source.replace('uses CallbackTypes, CallbackStorage, CallbackHandlers, CallbackWorker;',
                              'uses CallbackStorage, CallbackHandlers, CallbackWorker;\nvar LocalInit:^TInit;')
        bad.write_bytes(source.replace('\n','\r\n').encode('ascii'))
        out=WORK/'STM32G030F6/debug'
        assert (out/'build-result.json').exists()
        try:apc.build(bad,units,out,'debug')
        except CompatibilityError as exc:
            assert exc.code=='MP018' and exc.line==3,(exc.code,exc.line,str(exc))
            assert not (out/'build-result.json').exists()
            report['negative']={'code':exc.code,'line':exc.line,'staleMarkerRemoved':True,'diagnostic':str(exc)}
        else:raise AssertionError('Transitive callback type import accepted')
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/callback-unit-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
