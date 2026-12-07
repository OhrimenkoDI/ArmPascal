"""Read/copy user-authorized linker listings; never run tools in originals."""
from pathlib import Path
import hashlib,json,re,subprocess
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'legacy-snapshots/listings-20261207'
def sha(data):return hashlib.sha256(data).hexdigest()


def main():
    result={'createdUtc':datetime.now(timezone.utc).isoformat(),'status':'passed',
        'policy':'Originals read/copy only. Listings may be stale relative to sources; fingerprints prove saved bytes, not a reproducible build. Closed library listings remain ignored snapshots.',
        'files':[]}
    for manifest in sorted((ROOT/'legacy-snapshots/autonomy-20261206').glob('*/corpus-manifest.json')):
        data=json.loads(manifest.read_text(encoding='utf-8'));original=Path(data['original'])
        search=subprocess.run(['rg','--files','--hidden','--no-ignore','-g','*.lst',str(original)],capture_output=True,encoding='utf-8',check=False)
        if search.returncode not in (0,1):raise RuntimeError(search.stderr)
        for filename in sorted(search.stdout.splitlines()):
            src=Path(filename);rel=src.relative_to(original);dest=DEST/manifest.parent.name/rel
            raw=src.read_bytes();digest=sha(raw);dest.parent.mkdir(parents=True,exist_ok=True)
            if dest.exists():assert sha(dest.read_bytes())==digest,('Existing immutable listing differs',str(dest))
            else:dest.write_bytes(raw)
            assert sha(dest.read_bytes())==digest
            text=raw.decode('cp1251');lines=text.splitlines();library_counts={};functions={};label=None
            for number,line in enumerate(lines,1):
                if line.startswith('; end of '):label=None
                if line.startswith('; end of '):label=None
                match=re.match(r'^([_A-Za-z][A-Za-z0-9_$]*):$',line)
                if match and not match[1].startswith('L_'):label=(match[1],number)
                match=re.match(r'^;(__Lib_[^,]+),',line)
                if match:
                    lib=match[1];library_counts[lib]=library_counts.get(lib,0)+1
                    if label:functions.setdefault(lib,{})[label[0]]=label[1]
            result['files'].append(dict(project=manifest.parent.name,original=str(src),snapshot=str(dest.relative_to(ROOT)),
                sha256=digest,bytes=len(raw),lines=len(lines),savedHeader=lines[:3],libraries=library_counts,libraryFunctionLines=functions))
    result['fileCount']=len(result['files']);result['totalBytes']=sum(x['bytes'] for x in result['files'])
    (DEST/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/'reports/legacy-listing-inventory.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for project in sorted({x['project'] for x in result['files']}):
        rows=[x for x in result['files'] if x['project']==project]
        print(project,len(rows),'listings',sum(x['bytes'] for x in rows),'bytes',flush=True)


if __name__=='__main__':main()
