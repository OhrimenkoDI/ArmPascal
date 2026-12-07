"""Attempt owned-GPIO builds from verified immutable F401 project copies only."""
import json,datetime
import compare_targets as native
from compat.project import read_project
from compat.corpus import verify_snapshot
from compat.frontend import CompatibilityError
import apc

ROOT=native.ROOT


def main():
    report={'status':'checked build attempts; see individual outcomes','hardwareTested':False,
        'createdUtc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'projects':[],
        'note':'An explicit source list is supplied to apc.build; this is not a completed .mppar importer. Original project clock is recorded, not automatically configured.'}
    for project_id,project_file in [('GozStend','F401.mppar'),('ServoEEPROM','ServoEEPROM.mppar')]:
        snapshot=ROOT/'legacy-snapshots/autonomy-20261206'/project_id
        verify_snapshot(snapshot)
        cfg=read_project(snapshot/project_file)
        files=[(snapshot/f.replace('\\','/')).resolve() for f in cfg['files'] if f.lower().endswith('.mpas')]
        assert files and all(p.is_relative_to(snapshot.resolve()) and p.is_file() for p in files)
        definitions=[(snapshot/f.replace('\\','/')).resolve() for f in cfg['definesFiles']]
        assert all(p.is_relative_to(snapshot.resolve()) and p.is_file() for p in definitions)
        dependencies=json.loads((ROOT/'reports/include-dependencies.json').read_text(encoding='utf-8'))
        includes=[Path(p).resolve() for p in dependencies['bindings'].get(project_id+'/'+project_file,[])]
        for directory in includes:
            assert directory.is_relative_to(ROOT/'legacy-snapshots/include-dependencies')
            verify_snapshot(directory)
        out=ROOT/'build/owned-library-project-attempts'/project_id
        row={'id':project_id,'project':project_file,'target':cfg['target'],'projectClockHz':cfg['clockHz'],
            'snapshotVerified':True,'snapshotManifestSha256':native.sizes.sha(snapshot/'corpus-manifest.json'),
            'librarySelection':['gpio-f401'],'sourceHashes':{p.relative_to(snapshot).as_posix():native.sizes.sha(p) for p in files},
            'originalOptionalLibraries':cfg['libraries'],'definesFiles':[str(p) for p in definitions],'verifiedIncludeCopies':[str(p) for p in includes]}
        try:
            built=apc.build(files[0],files[1:],out,'release',target=cfg['target'],libraries=['gpio-f401'],defines_files=definitions,include_dirs=includes)
            row.update(status='compiled, not executed or hardware verified',build=built)
        except CompatibilityError as exc:
            assert not (out/'build-result.json').exists()
            row.update(status='rejected by compatibility validation',code=exc.code,line=exc.line,column=exc.column,
                path=str(exc.path).replace(str(snapshot),'<snapshot>'),diagnostic=exc.message,
                codeGenerated=(out/'generated').exists(),executed=False)
        except (ValueError,RuntimeError) as exc:
            assert not (out/'build-result.json').exists()
            row.update(status='build rejected',diagnostic=str(exc).replace(str(snapshot),'<snapshot>'),
                codeGenerated=(out/'generated').exists(),executed=False)
        report['projects'].append(row)
        print(project_id,row['status'],row.get('code',''),row.get('line',''),row.get('diagnostic','')[:250],flush=True)
    report['sourceHashes']={p:native.sizes.sha(ROOT/p) for p in ['tests/check_f401_projects.py','apc.py','compat/frontend.py','compat/sbits.py','compat/ram_scopes.py','compat/libraries.py','libraries/stm32/MikroGPIOF401.pas']}
    (ROOT/'reports/owned-library-project-attempts.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')


if __name__=='__main__':main()
