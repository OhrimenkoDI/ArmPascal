"""Copy only directories referenced by project includes; never execute originals."""
import json
from pathlib import Path
import re
import sys
import hashlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from compat.corpus import snapshot_project,verify_snapshot,sha
from compat.frontend import tokenize
from compat.project import read_source


def main():
    destination=ROOT/'reports/include-dependencies.json'
    if destination.exists():
        existing=json.loads(destination.read_text(encoding='utf-8'))
        for row in existing['directories']:
            snapshot=Path(row['snapshot']).resolve()
            if not snapshot.is_relative_to(ROOT/'legacy-snapshots/include-dependencies'):
                raise ValueError('Dependency snapshot escapes repository')
            verify_snapshot(snapshot)
            if sha(snapshot/'corpus-manifest.json')!=row['manifestSha256']:
                raise ValueError('Dependency manifest changed')
        print('Reused verified include snapshots; originals not refreshed')
        return
    corpus=json.loads((ROOT/'reports/corpus-matrix.json').read_text(encoding='utf-8'))
    report={'status':'passed','directories':[],'bindings':{},'references':[],'missing':[]}
    copied={}
    for project in corpus['projects']:
        snapshot=Path(project['snapshot']);manifest=verify_snapshot(snapshot)
        original=Path(manifest['original'])
        for cfg in project['configurations']:
            key=project['id']+'/'+cfg['projectPath'];dirs=[]
            original_root=(original/cfg['projectPath']).parent
            for module in cfg['modules']:
                path=snapshot/module['path']
                try:tokens=tokenize(read_source(path)[0],str(path))
                except (ValueError,UnicodeError):continue
                for token in tokens:
                    match=re.fullmatch(r'\{\$\s*(?:include|i)\s+(?:"([^"]+)"|([^\s]+))\s*\}',token.text,re.I) if token.kind=='directive' else None
                    if not match:continue
                    name=(match[1] or match[2]).replace('\\','/')
                    if ':' in name or name.startswith('/'):raise ValueError('Absolute dependency requires explicit review: '+name)
                    candidates=[(original/module['path']).parent/name,*[original_root/p.replace('\\','/')/name for p in cfg['paths']]]
                    found=next((p.resolve() for p in candidates if p.is_file()),None)
                    reference={'configuration':key,'module':module['path'],'line':token.line,'include':name}
                    if found is None:
                        report['missing'].append(reference);continue
                    directory=found.parent
                    if directory not in copied:
                        label=hashlib.sha256(str(directory).lower().encode()).hexdigest()[:16]
                        dest=ROOT/'legacy-snapshots/include-dependencies'/label
                        result=snapshot_project(directory,dest)
                        copied[directory]=dest
                        report['directories'].append({'original':str(directory),'snapshot':str(dest),
                                                       'manifestSha256':sha(dest/'corpus-manifest.json'),
                                                       'files':result['files']})
                    dest=copied[directory]
                    if str(dest) not in dirs:dirs.append(str(dest))
                    report['references'].append({**reference,'original':str(found),
                                                  'copy':str(dest/found.name),'sha256':sha(dest/found.name)})
            report['bindings'][key]=dirs
    if report['missing']:report['status']='partial; missing includes'
    destination.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print('Copied dependency directories:',len(copied),'references:',len(report['references']))


if __name__=='__main__':main()
