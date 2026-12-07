"""Verify binary identity of the default (no-library) regression builds."""
import json,subprocess,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASELINE='bd3fe39'
REPORTS=['byte-constant-tests','char-call-tests','signed-hex-tests','scoped-alias-tests','record-member-tests',
    'float-format-tests','soft-rounding-control','sbit-expression-tests','sbit-shift-tests','ram-bit-tests',
    'bit-condition-tests','callback-unit-tests','string-import-tests']


def binary_hashes(data,path=()):
    found={}
    if isinstance(data,dict):
        for key,value in data.items():
            if key=='binSha256':found['/'.join(path+(key,))]=value
            else:found.update(binary_hashes(value,path+(key,)))
    elif isinstance(data,list):
        for i,value in enumerate(data):found.update(binary_hashes(value,path+(str(i),)))
    return found


def main():
    report={'status':'running','baselineCommit':subprocess.check_output(['git','rev-parse',BASELINE],cwd=ROOT,text=True).strip(),
        'scope':'Only binSha256 entries of listed already-rerun reports; no claim about unlisted images or whole legacy programs.',
        'reports':{},'matchingImages':0}
    try:
        for name in REPORTS:
            relative='reports/'+name+'.json';path=ROOT/relative
            old=json.loads(subprocess.check_output(['git','show',BASELINE+':'+relative],cwd=ROOT))
            new=json.loads(path.read_text(encoding='utf-8'));assert new['status']=='passed',name
            a,b=binary_hashes(old),binary_hashes(new);assert a and a.keys()==b.keys(),name
            differences=[key for key in a if a[key]!=b[key]]
            assert not differences,(name,differences)
            report['reports'][name]={'matchingImages':len(a),'currentReportSha256':hashlib.sha256(path.read_bytes()).hexdigest()}
            report['matchingImages']+=len(a)
        report['status']='passed'
        print(report['matchingImages'],'default regression BIN hashes identical to',BASELINE)
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/runtime-library-default-regression.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
