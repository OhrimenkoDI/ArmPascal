"""Scope/address binding on immutable projects and actual ARM helper calls.

Not an automatic Pascal expression translator; production sbit remains guarded.
"""
import json
from pathlib import Path
from dataclasses import asdict
import compare_targets as native
import investigate_bits as oracle
import run_gpio as gpio
from compat.frontend import tokenize,CompatibilityError
from compat.callback_project import CallbackProject
from compat.sbit_bindings import bind_local_sbits
from compat.project import read_source
from compat.corpus import verify_snapshot
from compat.preprocessor import preprocess,remap_error
from compat.includes import IncludeResolver
from compat.device_flags import KNOWN_PREDEFINED
from compat.targets import TARGETS
from emulator_version import engine_info

ROOT=native.ROOT;WORK=ROOT/'build/sbit-binding-tests'


def inventory(report):
    matrix=json.loads((ROOT/'reports/corpus-matrix.json').read_text(encoding='utf-8'))
    assert matrix['status']=='passed inventory; full projects not yet built'
    report['corpusMatrixSha256']=native.sizes.sha(ROOT/'reports/corpus-matrix.json')
    deps_path=ROOT/'reports/include-dependencies.json'
    deps=json.loads(deps_path.read_text(encoding='utf-8'));verified=set()
    for item in deps['directories']:
        path=Path(item['snapshot']).resolve()
        assert path.is_relative_to(ROOT/'legacy-snapshots/include-dependencies')
        verify_snapshot(path);assert native.sizes.sha(path/'corpus-manifest.json')==item['manifestSha256']
        verified.add(str(path))
    assert all(p in verified for paths in deps['bindings'].values() for p in paths)
    report['includeDependenciesSha256']=native.sizes.sha(deps_path)
    for project in matrix['projects']:
        snapshot=Path(project['snapshot']).resolve()
        assert snapshot.is_relative_to(ROOT/'legacy-snapshots')
        verify_snapshot(snapshot)
        assert native.sizes.sha(snapshot/'corpus-manifest.json')==project['snapshotManifestSha256']
        for config in project['configurations']:
            identity=project['id']+'/'+config['projectPath']
            resolver=IncludeResolver([snapshot],deps['bindings'].get(identity,[]))
            texts=[];paths=[];errors=[];maps={}
            for entry in config['modules']:
                path=(snapshot/entry['path']).resolve();assert path.is_relative_to(snapshot)
                assert native.sizes.sha(path)==entry['sha256']
                try:text,mapping=preprocess(read_source(path)[0],str(path),set(config['conditionalFlags']),include_loader=resolver,known_flags=KNOWN_PREDEFINED)
                except CompatibilityError as exc:
                    errors.append({'path':entry['path'],'code':exc.code,'line':exc.line,'message':exc.message});continue
                texts.append(text);paths.append(path);maps[str(path)]=mapping
            context=CallbackProject(texts,paths)
            row={'target':config['target'],'preprocessingGaps':errors,'modules':[]}
            for module in context.modules:
                count=module.keys.count('sbit')
                if not count:continue
                item={'path':Path(module.path).relative_to(snapshot).as_posix(),'sha256':native.sizes.sha(Path(module.path)),
                    'sbitTokens':count}
                try:bindings=bind_local_sbits(module.tokens,module.path,config['target'],context)
                except CompatibilityError as exc:
                    exc=remap_error(exc,maps[module.path])
                    item.update(status='rejected',code=exc.code,line=exc.line,column=exc.column,message=exc.message,
                        diagnosticPath=str(exc.path).replace(str(ROOT/'legacy-snapshots'),'<snapshots>'))
                else:item.update(status='bound declarations only',bindings={name:asdict(b) for name,b in bindings.items()})
                row['modules'].append(item)
            report['corpus'][identity]=row
            accepted=sum(m['status']=='bound declarations only' for m in row['modules'])
            print(identity,f'{accepted}/{len(row["modules"])} sbit modules bound; not compilation',flush=True)
    hx=next(m for m in report['corpus']['GozStend/F401.mppar']['modules'] if m['path']=='uHX711.mpas')
    assert hx['status']=='bound declarations only' and len(hx['bindings'])==7,hx
    adxl=next(m for m in report['corpus']['GozStend/F401.mppar']['modules'] if m['path']=='uADXL345Soft.mpas')
    assert adxl['status']=='bound declarations only' and len(adxl['bindings'])==3,adxl


def main():
    baseline_path=ROOT/'reports/bit-investigation.json'
    baseline=json.loads(baseline_path.read_text(encoding='utf-8'));assert baseline['status']=='passed'
    for path,digest in baseline['sourceHashes'].items():assert native.sizes.sha(ROOT/path)==digest,path
    assert baseline['fpcSha256']==native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
    gpio.WORK=WORK;oracle.WORK=WORK/'probe';native.WORK=WORK/'native-definitions'
    source=oracle.prepare();tokens=[t for t in tokenize(source.read_text(encoding='ascii')) if t.kind not in ('space','comment')]
    tracked=['tests/run_sbit_bindings.py','tests/test_sbit_bindings.py','compat/sbit_bindings.py',
             'compat/gpio.py','compat/callback_project.py','compat/scoped_aliases.py','compat/records.py',
             'tests/run_gpio.py','tests/investigate_bits.py','tests/arm_emulator.py','compat/armbuild.py']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
        'fpcSha256':baseline['fpcSha256'],'baselineSha256':native.sizes.sha(baseline_path),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'corpus':{},
        'scope':'Local declaration/scope/address binding only. Production sbit MP003 remains. ARM program uses the existing fixture-specific explicit port, with helper bodies derived from parsed bindings. Not automatic expression translation or a full legacy project build.'}
    try:
        inventory(report)
        for name in baseline['targets']:
            target = TARGETS[name]
            compiler=native.prepare_native(target);regs=oracle.addresses(compiler,target)
            bound=bind_local_sbits(tokens,str(source),target.name)
            inp=bound['inputbit'];outp=bound['outputbit']
            assert inp.address==regs['GPIOA_IDR'] and outp.address==regs['GPIOA_ODR']
            text=gpio.source_with_layer(source,target,regs)
            start=text.index('function ReadInput:');end=text.index('begin\n  SampleIndex:=0;')
            helpers=f'''function ReadInput:dword;begin Result:={inp.read_expression()};end;
function ReadOutput:dword;begin Result:={outp.read_expression()};end;
procedure WriteOutput(Payload:byte);begin {outp.write_statement('Payload')};end;
'''
            text=text[:start]+helpers+text[end:]
            # Test the explicit sbit NOT emitter too, without claiming a parser.
            text=text.replace('(ReadInput xor 1)',inp.inverted_expression()).replace('(ReadOutput xor 1)',outp.inverted_expression())
            expected,trace=oracle.reference(target,regs)
            assert expected==baseline['targets'][target.name]['default']['values']
            assert trace==oracle.normalize(baseline['targets'][target.name]['default']['trace'])
            row=report['targets'][target.name]={'bindings':{n:asdict(b) for n,b in bound.items()}}
            for profile in ('debug','release'):
                out,meta=gpio.compile_source(text,target,profile,'local-bindings')
                data=oracle.observe(out,meta,target,compiler,fpc=True)
                assert data['values']==expected and oracle.normalize(data['trace'])==trace,(target.name,profile)
                row[profile]={**meta,**data}
            print(target.name,'parsed binding helper code matches native values/MMIO D/R',flush=True)
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/sbit-binding-tests.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')


if __name__=='__main__':main()
