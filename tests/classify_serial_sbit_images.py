"""Read-only whole-image classification against content-addressed baseline BINs."""
import json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    path=ROOT/'reports/serial-sbit-regressions.json';manifest=json.loads(path.read_bytes());assert manifest['status']=='passed'
    baseline=ROOT/'build/serial-sbit-regressions/baseline-images'
    wanted={r['after'] for g in manifest['changedImages'] for r in g['changes'] if r['after']}
    found={}
    for p in (ROOT/'build').rglob('*.bin'):
        if baseline in p.parents:continue
        digest=sha(p)
        if digest in wanted:found.setdefault(digest,p)
    rows=[]
    for group in manifest['changedImages']:
        for item in group['changes']:
            row={'report':group['report'],**item}
            if item['before'] is None:row['classification']='new measurement'
            elif item['after'] is None:row['classification']='removed measurement'
            else:row['classification']='changed binary'
            if item['after']:
                assert item['after'] in found,('Current image missing',row)
                new=found[item['after']];row['path']=new.relative_to(ROOT).as_posix();row['afterBytes']=new.stat().st_size
            if item['before']:
                old=baseline/(item['before']+'.bin')
                if old.exists():
                    assert sha(old)==item['before'];row['baselinePreserved']=True;row['beforeBytes']=old.stat().st_size
                    if item['after']:
                        a=old.read_bytes();b=new.read_bytes();row['differentBytes']=sum(x!=y for x,y in zip(a,b))+abs(len(a)-len(b))
                else:row['baselinePreserved']=False
            rows.append(row)
    result={'status':'classified','sourceHashes':{'tests/classify_serial_sbit_images.py':sha(Path(__file__))},
      'regressionReportSha256':sha(path),'scope':'Whole BIN hashes/bytes. Changed code is never relabelled as identical; old physical results are not transferred to a changed image.',
      'rows':rows,'summary':{'changedEntries':len(rows),'newMeasurements':sum(r['classification']=='new measurement' for r in rows),
        'pairedBinariesCompared':sum(r.get('baselinePreserved',False) and bool(r['after']) for r in rows),
        'missingBaselineImages':sum(r.get('baselinePreserved') is False for r in rows)}}
    (ROOT/'reports/serial-sbit-image-classification.json').write_bytes((json.dumps(result,indent=2)+'\n').encode());print(result['summary'])
if __name__=='__main__':main()
