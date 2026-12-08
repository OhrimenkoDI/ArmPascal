"""Explicit derived-copy experiment; not an automatic project import policy."""
from pathlib import Path
from datetime import datetime,timezone
import json,hashlib
import apc
from compat.project import read_project,read_source
from compat.corpus import verify_snapshot
from compat.frontend import tokenize,CompatibilityError
from run_systick_legacy import corrected_unit
ROOT=apc.ROOT;WORK=ROOT/'build/f401-explicit-imports'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
    verify_snapshot(snapshot);cfg=read_project(snapshot/'F401.mppar')
    files=[(snapshot/f.replace('\\','/')).resolve() for f in cfg['files'] if f.lower().endswith('.mpas')]
    assert all(p.is_relative_to(snapshot.resolve()) and p.is_file() for p in files)
    main_original=files[0]
    assert sha(main_original)=='992f5f29c8eba802b4eb1a320b168d8b980401cb63c76b92559e83b8e6a06f58'
    source,encoding=read_source(main_original)
    sig=lambda text:[t for t in tokenize(text) if t.kind not in ('comment','space')]
    tokens=sig(source);assert tokens[0].text.lower()=='program' and tokens[2].text==';'
    assert tokens[3].text.lower()!='uses'
    modules=[]
    for path in files[1:]:
        unit=sig(read_source(path)[0]);assert unit[0].text.lower()=='unit' and unit[2].text==';'
        modules.append(unit[1].text)
    assert len(set(m.lower() for m in modules))==len(modules)
    addition='\r\nuses '+', '.join(modules)+';\r\n'
    source=source[:tokens[2].end]+addition+source[tokens[2].end:]
    copied=WORK/'inputs'/main_original.name;copied.parent.mkdir(parents=True,exist_ok=True)
    copied.write_bytes(source.encode(encoding));files[0]=copied
    original,derived,correction=corrected_unit()
    assert sum(p==original for p in files)==1
    files=[derived if p==original else p for p in files]
    definitions=[(snapshot/f.replace('\\','/')).resolve() for f in cfg['definesFiles']]
    assert all(p.is_relative_to(snapshot.resolve()) and p.is_file() for p in definitions)
    dependencies=json.loads((ROOT/'reports/include-dependencies.json').read_bytes())
    includes=[Path(p).resolve() for p in dependencies['bindings'].get('GozStend/F401.mppar',[])]
    for folder in includes:
        assert folder.is_relative_to(ROOT/'legacy-snapshots/include-dependencies');verify_snapshot(folder)
    tracked=['tests/investigate_f401_explicit_imports.py','tests/run_systick_legacy.py','apc.py']
    tracked+=sorted(p.relative_to(ROOT).as_posix() for p in (ROOT/'compat').glob('*.py'))
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,'executed':False,
      'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
      'scope':'Explicit USES in a separate derived main, plus previously explicit SysTick correction. Diagnostic experiment only: namespace/type-collision equivalence is not certified. No generic implicit-import implementation, no original edits, no firmware execution.',
      'sourceHashes':{p:sha(ROOT/p) for p in tracked},
      'inputHashes':{str(p.relative_to(ROOT)):sha(p) for p in [*files,*definitions]},
      'mainCorrection':{'original':str(main_original.relative_to(ROOT)),'originalSha256':sha(main_original),'derived':str(copied.relative_to(ROOT)),'derivedSha256':sha(copied),'insertedText':addition},
      'reloadCorrection':correction,'target':cfg['target'],'projectClockHz':cfg['clockHz'],'libraries':['gpio-f401','nvic-f401','systick-f401']}
    try:
        built=apc.build(files[0],files[1:],WORK/'output','release',target=cfg['target'],libraries=report['libraries'],defines_files=definitions,include_dirs=includes)
        report.update(status='compiled derived experiment only',build=built)
    except CompatibilityError as exc:
        report.update(status='rejected by compatibility validation',code=exc.code,line=exc.line,column=exc.column,path=str(exc.path),diagnostic=exc.message)
    except (ValueError,RuntimeError) as exc:report.update(status='build rejected',diagnostic=str(exc))
    finally:
        verify_snapshot(snapshot)
        assert all(sha(ROOT/p)==h for p,h in report['inputHashes'].items())
        (ROOT/'reports/f401-explicit-imports-investigation.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(report['status'],report.get('code',''),report.get('diagnostic',''),flush=True)

if __name__=='__main__':main()
