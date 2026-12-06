"""Create/reuse immutable project snapshots; inventory frontend and target gaps."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.corpus import analyse_project, snapshot_project, sha


def main():
    report = {'status':'running', 'hardwareTested':False, 'projects':[],
              'note':'Frontend acceptance is not compilation, linking or hardware validation.'}
    try:
        for cfg in json.loads((ROOT/'tests/corpus-projects.json').read_text()):
            snapshot = ROOT/'legacy-snapshots/autonomy-20261206'/cfg['id']
            manifest = snapshot_project(cfg['path'], snapshot)
            all_projects = [r['path'] for r in manifest['files'] if r['path'].lower().endswith('.mppar')]
            projects = [snapshot/p for p in all_projects if Path(p).parent == Path('.')]
            row = {'id':cfg['id'],'snapshot':str(snapshot),'snapshotManifestSha256':sha(snapshot/'corpus-manifest.json'),
                   'copiedFiles':len(manifest['files']),'copiedBytes':sum(r['bytes'] for r in manifest['files']),
                   'skippedLinks':manifest['skippedLinks'],'configurations':[],
                   'additionalProjectFilesNotSelected':[p for p in all_projects if Path(p).parent != Path('.')]}
            for project in projects:
                result = analyse_project(project, snapshot)
                row['configurations'].append(result)
                print(cfg['id'],project.name,result['target'],
                      f"frontend {result['frontendAccepted']}/{result['sourceModules']}",result['firstDiagnosticCounts'])
            report['projects'].append(row)
        report['status']='passed inventory; full projects not yet built'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/corpus-matrix.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')


if __name__ == '__main__':main()
