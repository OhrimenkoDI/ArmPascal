"""Classify complete BIN changes without modifying any binary or acceptance hash."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    path=ROOT/'reports/extraction-regressions.json';manifest=json.loads(path.read_bytes());assert manifest['status']=='passed'
    changes=[c for row in manifest['changedImages'] for c in row['changes']]
    wanted={r['after'] for r in changes if r['after']};found={}
    # Existing test images are read only. The compiler-identification text is
    # changed in memory solely to prove an exact one-byte difference to baseline.
    for candidate in (ROOT/'build').rglob('*.bin'):
        if not wanted-found.keys():break
        data=candidate.read_bytes();digest=hashlib.sha256(data).hexdigest()
        if digest in wanted and digest not in found:
            old=data.replace(b'[2026/12/08]',b'[2026/12/06]')
            found[digest]={'path':candidate.relative_to(ROOT).as_posix(),'bytes':len(data),
                'compilerDateOccurrences':data.count(b'[2026/12/08]'),'oldDateOnlySha256':hashlib.sha256(old).hexdigest()}
    rows=[]
    for group in manifest['changedImages']:
        for item in group['changes']:
            evidence=found.get(item['after']);assert evidence,('Image missing',group['report'],item)
            date_only=evidence['compilerDateOccurrences']==1 and evidence['oldDateOnlySha256']==item['before']
            rows.append({'report':group['report'],**item,**evidence,'classification':'compiler date only; executable bytes identical' if date_only else 'other binary changes; requires code/result review'})
    report={'status':'classified','sourceHashes':{'tests/classify_extraction_images.py':sha(Path(__file__))},
        'regressionReportSha256':sha(path),'scope':'Read-only exact whole-BIN comparison. Date substitution only in memory to explain hash differences; no image or hardware acceptance hash is replaced.',
        'rows':rows,'summary':{'changedEntries':len(rows),'dateOnlyEntries':sum(r['classification'].startswith('compiler date only') for r in rows)}}
    (ROOT/'reports/extraction-image-classification.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(report['summary'],flush=True)
    for r in rows:
        if not r['classification'].startswith('compiler date only'):print(r['report'],r['key'],r['path'],flush=True)
if __name__=='__main__':main()
