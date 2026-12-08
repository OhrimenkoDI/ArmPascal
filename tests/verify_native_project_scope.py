"""Read-only verification of the bounded native visibility/comment observations."""
from pathlib import Path
import hashlib,json
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    report=ROOT/'reports/native-project-scope-investigation.json'
    r=json.loads(report.read_bytes())
    assert r['status']=='observed native behavior' and r['summary']=={'cases':46,'compiled':16}
    assert not r['hardwareTested']
    assert all(sha(ROOT/p)==h for p,h in r['sourceHashes'].items())
    expected={'main-cli-project-all-uses':[26,13], 'all-cli-project-all-no-uses':[26,13],
      'all-cli-project-all-uses':[26,13], 'main-cli-project-main-uses':[26,13],
      'private-names-independent':[17,29],
      'worker-explicit-public-all-cli-project-all':[26,1],
      'worker-explicit-public-main-cli-project-all':[26,1],
      'comment-brace':[17,29],'comment-paren':[17,29],'comment-mixed':[17,29]}
    for order in (0,1):
        for uses,value in [('none',2 if order==0 else 1),('one',2),('two',1)]:
            expected[f'collision-type-{order}-{uses}']=[value,1]
    names=set()
    for c in r['cases']:
        assert c['case'] not in names;names.add(c['case'])
        assert all(sha(ROOT/p)==h for p,h in c['sourceHashes'].items())
        folder=ROOT/'build/native-project-scope'/c['case']
        assert sha(folder/'compiler.log')==c['logSha256']
        assert sha(Path(c['command'][0]))==r['compilerSha256']
        assert c['compiled']==(c['case'] in expected)
        if c['compiled']:
            assert c['values']==expected[c['case']]
            assert sha(folder/'NativeScopeProbe.bin')==c['imageSha256']
            assert sha(folder/'NativeScopeProbe.lst')==c['listingSha256']
        else:
            phrase='Redefinition' if c['case'].startswith(('duplicate-','unused-public-duplicate','collision-')) else 'Syntax error' if 'implementation' in c['case'] else 'was not declared'
            assert phrase in c['diagnostic'],c['case']
    assert set(expected)<=names
    print('46 native observations verified: 16 image/results pairs, 30 expected rejections.')

if __name__=='__main__':main()
