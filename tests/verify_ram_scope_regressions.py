"""Check actual existing bit-probe BINs against the pre-scope commit."""
import json,subprocess,hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE='0988edc6375d1580860ce16200be03535de723ba'
REPORTS=['sbit-expression-tests.json','sbit-shift-tests.json','ram-bit-tests.json',
         'bit-condition-tests.json','gpioc-tests.json']


def images(obj,path=''):
    result={}
    if isinstance(obj,dict):
        for key,value in obj.items():
            if key=='binSha256':result[path+'/'+key]=value
            else:result.update(images(value,path+'/'+key))
    elif isinstance(obj,list):
        for i,value in enumerate(obj):result.update(images(value,path+'/'+str(i)))
    return result


def main():
    report={'status':'running','baselineCommit':BASE,'hardwareTested':False,'reports':{},
        'scope':'Existing bit probe BIN identities only. Newly enabled local/parameter/recursive cases are checked separately.',
        'sourceHashes':{'tests/verify_ram_scope_regressions.py':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}}
    for name in REPORTS:
        path=ROOT/'reports'/name
        before=json.loads(subprocess.check_output(['git','show',BASE+':reports/'+name],cwd=ROOT))
        after=json.loads(path.read_text(encoding='utf-8'))
        assert after['status']=='passed',(name,after['status'])
        for source,digest in after['sourceHashes'].items():
            assert hashlib.sha256((ROOT/source).read_bytes()).hexdigest()==digest,(name,'stale source',source)
        a,b=images(before),images(after)
        assert a and a==b,(name,'BIN identity changed',[k for k in set(a)|set(b) if a.get(k)!=b.get(k)][:10])
        report['reports'][name]={'identicalImages':len(a),'reportSha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    report['identicalImages']=sum(r['identicalImages'] for r in report['reports'].values())
    report['status']='passed'
    (ROOT/'reports/ram-scope-regression-identity.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report['identicalImages'],'existing BINs identical to',BASE)


if __name__=='__main__':main()
