"""Full F401 build attempts with explicit core libraries and one derived-copy experiment."""
import json
from datetime import datetime,timezone
from pathlib import Path
import apc
from compat.project import read_project
from compat.corpus import verify_snapshot
from compat.frontend import CompatibilityError
from run_systick_legacy import corrected_unit
from run_nvic import sha

ROOT=apc.ROOT;LIBRARIES=['gpio-f401','nvic-f401','systick-f401']

def main():
    report={'status':'checked build attempts; see individual outcomes','hardwareTested':False,'createdUtc':datetime.now(timezone.utc).isoformat(),'projects':[],
        'note':'Explicit source list and owned libraries. Project clock is recorded, not configured. Full images are not run; no source or snapshot is modified.'}
    original,derived,correction=corrected_unit()
    for project_id,project_file,use_correction in [('GozStend','F401.mppar',False),('GozStend','F401.mppar',True),('ServoEEPROM','ServoEEPROM.mppar',False)]:
        snapshot=ROOT/'legacy-snapshots/autonomy-20261206'/project_id;verify_snapshot(snapshot)
        cfg=read_project(snapshot/project_file)
        files=[(snapshot/f.replace('\\','/')).resolve() for f in cfg['files'] if f.lower().endswith('.mpas')]
        assert all(p.is_relative_to(snapshot.resolve()) and p.is_file() for p in files)
        originals={p.name:sha(p) for p in files}
        definitions=[(snapshot/f.replace('\\','/')).resolve() for f in cfg['definesFiles']]
        assert all(p.is_relative_to(snapshot.resolve()) and p.is_file() for p in definitions)
        dependencies=json.loads((ROOT/'reports/include-dependencies.json').read_text(encoding='utf-8'))
        includes=[Path(p).resolve() for p in dependencies['bindings'].get(project_id+'/'+project_file,[])]
        for directory in includes:
            assert directory.is_relative_to(ROOT/'legacy-snapshots/include-dependencies');verify_snapshot(directory)
        if use_correction:
            assert sum(p==original for p in files)==1
            files=[derived if p==original else p for p in files]
        out=ROOT/'build/systick-project-attempts'/(project_id+('-reload-corrected' if use_correction else '-original'))
        row={'id':project_id,'project':project_file,'target':cfg['target'],'projectClockHz':cfg['clockHz'],'librarySelection':LIBRARIES,
            'snapshotVerified':True,'snapshotManifestSha256':sha(snapshot/'corpus-manifest.json'),'sourceHashes':originals,
            'derivedCorrection':correction if use_correction else None,'executed':False}
        try:
            built=apc.build(files[0],files[1:],out,'release',target=cfg['target'],libraries=LIBRARIES,defines_files=definitions,include_dirs=includes)
            row.update(status='compiled, not executed or hardware verified',build=built)
        except CompatibilityError as exc:
            assert not (out/'build-result.json').exists()
            row.update(status='rejected by compatibility validation',code=exc.code,line=exc.line,column=exc.column,
                path=str(exc.path).replace(str(snapshot),'<snapshot>').replace(str(derived.parent),'<derived-copy>'),diagnostic=exc.message,codeGenerated=(out/'generated').exists())
        except (ValueError,RuntimeError) as exc:
            assert not (out/'build-result.json').exists()
            row.update(status='build rejected',diagnostic=str(exc).replace(str(snapshot),'<snapshot>').replace(str(derived.parent),'<derived-copy>'),codeGenerated=(out/'generated').exists())
        verify_snapshot(snapshot);report['projects'].append(row)
        print(project_id,'derived' if use_correction else 'original',row['status'],row.get('code',''),row.get('line',''),row.get('diagnostic','')[:700],flush=True)
    tracked=['tests/check_systick_projects.py','tests/run_systick_legacy.py','compat/project.py','apc.py','compat/frontend.py','compat/record_constants.py','compat/records.py','compat/strings.py','compat/libraries.py','compat/systick.py','libraries/stm32/MikroSysTickF401.pas','libraries/stm32/MikroNVICF401.pas','libraries/stm32/MikroGPIOF401.pas']
    report['sourceHashes']={p:sha(ROOT/p) for p in tracked}
    (ROOT/'reports/systick-project-attempts.json').write_bytes((json.dumps(report,indent=2,ensure_ascii=False)+'\n').encode())

if __name__=='__main__':main()
