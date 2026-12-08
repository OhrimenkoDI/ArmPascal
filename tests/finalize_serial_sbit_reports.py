"""Canonicalize fresh JSON and propagate formatting-only report fingerprints."""
import json,hashlib,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    manifest_path=ROOT/'reports/serial-sbit-regressions.json';manifest=json.loads(manifest_path.read_bytes());assert manifest['status']=='passed'
    assert all(sha(ROOT/'reports'/r['report'])==r['reportSha256'] for r in manifest['reports'])
    tracked=subprocess.check_output(['git','diff','--name-only','--','reports'],cwd=ROOT,text=True).splitlines()
    added=subprocess.check_output(['git','ls-files','--others','--exclude-standard','--','reports'],cwd=ROOT,text=True).splitlines()
    names={p for p in tracked+added if p.endswith('.json') and p!='reports/serial-sbit-regressions.json'}
    names.update('reports/'+r['report'] for r in manifest['reports'])
    paths=[ROOT/p for p in sorted(names)];translations={};normalizations=list(manifest.get('normalizations',[]))
    def update(value):
        if isinstance(value,dict):return {k:update(v) for k,v in value.items()}
        if isinstance(value,list):return [update(v) for v in value]
        if isinstance(value,str):
            visited=set()
            while value in translations and value not in visited:
                visited.add(value);value=translations[value]
        return value
    for iteration in range(12):
        changed=False
        for path in paths:
            raw=path.read_bytes();data=json.loads(raw);old=hashlib.sha256(raw).hexdigest();new_data=update(data)
            normalized=(json.dumps(new_data,indent=2,ensure_ascii=True)+'\n').encode() if new_data!=data else raw.replace(b'\r\n',b'\n')
            if normalized!=raw:
                path.write_bytes(normalized);new=sha(path);translations[old]=new;changed=True
                normalizations.append({'path':path.relative_to(ROOT).as_posix(),'before':old,'after':new})
        if not changed:break
    else:raise AssertionError('Report fingerprint dependency cycle')
    for row in manifest['reports']:
        path=ROOT/'reports'/row['report'];data=json.loads(path.read_bytes());assert data['status']==row['status'];row['reportSha256']=sha(path)
    manifest['normalizations']=normalizations
    manifest['sourceHashes']['tests/finalize_serial_sbit_reports.py']=sha(Path(__file__))
    assert all(sha(ROOT/p)==h for p,h in manifest['sourceHashes'].items())
    manifest_path.write_bytes((json.dumps(manifest,indent=2)+'\n').encode())
    print(len(paths),'reports canonicalized;',len(normalizations),'format/fingerprint steps')
if __name__=='__main__':main()
