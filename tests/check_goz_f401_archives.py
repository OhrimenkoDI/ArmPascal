"""Rebuild retained F401RC copies and check archived evidence offline only."""
from pathlib import Path
import sys,json,hashlib,struct,re
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import apc
import f401_ram_runner as ram
from compat import armbuild
from compat.corpus import verify_snapshot
from compat.project import build_inputs
WORK=ROOT/'build/rc-1431'
BASE8=ROOT/'build/ordinary-units-1052/projects/private/GozStend'
BASE9=ROOT/'build/goz-f401-native-debug/20261208T094054Z/inputs'
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    return json.loads(p.read_bytes())
def report(name):
    return read(ROOT/'reports'/('goz-f401-'+name+'.json'))
def copied():
    verify_snapshot(BASE8)
    oracle=report('native-debug')['sourceHashes']
    for name,digest in oracle.items():
        assert sha(BASE9/name)==digest,name
    for folder in (BASE8,BASE9):
        files,defs,search,meta=build_inputs(folder/'F401.mppar',[])
        assert len(files)==10 and not defs and not search
        for p in files:
            assert p.parent==folder and sha(p)==oracle[p.name]
    return {name:digest for name,digest in oracle.items() if name.endswith('.mpas')}
def folders():
    return [('hx711',BASE9,ROOT/'build/goz-f401-hx711-sign/candidate'/p,p) for p in ['release','debug']]+[
            ('full',BASE8,ROOT/'build/goz-full'/p,p) for p in ['release','debug']]+[
            ('sram',BASE8,ROOT/report('full-bench')['logs']/'image','release')]
def options(archive):
    meta=read(archive/'build-result.json')
    return dict(libraries=[r['id'] for r in meta['runtimeLibraries']],
                fixes=list(dict.fromkeys(r['id'] for r in meta['sourceFixes'])),
                rtl_profile='compact',fpu='hardware' if meta.get('fpu')=='FPV4_S16' else 'soft',
                optimize_size='-Os' in meta.get('optimizationFlags',[]))
def rebuild(kind,base,archive,profile):
    opts=options(archive)
    assert sha(base/'F401.mppar')==read(archive/'build-result.json')['legacyProject']['sha256']
    out=WORK/kind/profile
    if kind=='sram':
        target=ram.ram_target('STM32F401RC',0xC000)
        backend=ram.ram_backend(apc.backend(),target)
        with patch.object(apc,'backend',lambda:backend),patch.object(armbuild,'get_target',lambda name:target if name==target.name else ram.get_target(name)):
            return apc.build(base/'F401.mppar',[],out,profile,target=target.name,**opts)
    return apc.build(base/'F401.mppar',[],out,profile,**opts)

def symbols(path):
    out={}
    for line in (path/'MyProject.symbols.txt').read_text().splitlines():
        fields=line.split()
        if len(fields)!=3:
            continue
        addr,kind,s=fields
        if kind in ('T','t','B','b','D','d','R','r') and int(addr,16)>0x7000000:
            out[s]=int(addr,16)
    return out



def calls(path):
    result=[]
    owner=None
    for line in (path/'MyProject.disasm.txt').read_text(encoding='utf-8',errors='replace').splitlines():
        label=re.fullmatch(r'[\da-f]+ <([^>]+)>:',line)
        call=re.search(r'\sbl(?:\.w)?\s+[\da-f]+ <([^>]+)>',line)
        if label:
            owner=label[1]
        if call:
            assert owner
            result.append((owner,call[1]))
    return result


def describe(path, origin):
    m=read(path/'build-result.json')
    image=path/'MyProject.bin'
    assert sha(image)==m['sha256']
    assert len(m['legacyProject']['sources'])==10 and not m['legacyProject']['excludedUnits']
    sp,pc=struct.unpack_from('<II',image.read_bytes())
    assert sp==0x20010000 and pc&1 and origin<=pc<origin+image.stat().st_size
    return dict({key:m.get(key) for key in ('sha256','flashBytes','staticRamBytes','rtlFingerprint','optimizationFlags')},
                stack=hex(sp),reset=hex(pc))


def check_unadapted_dma(kind, base, archive):
    """Keep the one-option negative control separate from the archived build."""
    opts = options(archive)
    opts['fixes'].remove('goz-adxl-hardware-i2c')
    out = WORK/'without-adxl-fix'/kind/'release'
    try:
        apc.build(base/'F401.mppar', [], out, 'release', **opts)
    except apc.CompatibilityError as error:
        message = str(error)
        assert 'uADXL345401.mpas(205,3) Error: MP038:' in message, message
        assert 'I2C1 DMA1 stream 7' in message and not (out/'build-result.json').exists()
        return message[message.index('uADXL345401.mpas'):]
    raise AssertionError('Reassess DMA support before removing the archived conversion')


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    hashes=copied()
    bench=report('full-bench')
    hw=report('hx711-sign-hardware-20261209')
    for test,count in [(bench,4),(hw,3)]:
        assert test['status']=='passed' and len(test['samples'])==count
        assert all(not (s['hfsr'] or s['cfsr'] or any(s['tim3Ccr'])) for s in test['samples'])
    assert bench['armReply']==bench['nativeReplyBefore']
    assert bench['nativeReplyAfter']==' '.join([bench['armReply']]*2)
    assert hw['releaseReplies']==[hw['baselineReply']]*3 and len(hw['readback'])==2
    checks=[]
    for kind,base,archive,profile in folders():
        origin=0x20000000 if kind=='sram' else 0x08000000
        before=describe(archive,origin)
        if kind=='full':
            ref=next(x for x in report('full-build')['images'] if x['profile']==profile)
            assert ref['binSha256']==before['sha256']
        elif kind=='sram':
            assert bench['imageSha256']==before['sha256']
        elif profile=='release':
            assert hw['sha256']==before['sha256']
            for row in hw['readback']:
                path=ROOT/hw['evidenceDirectory']/row['file']
                assert row['sha256']==sha(path) and path.read_bytes()==(archive/'MyProject.bin').read_bytes()
        rebuild(kind,base,archive,profile)
        out=WORK/kind/profile
        after=describe(out,origin)
        if before['optimizationFlags']:
            assert before['optimizationFlags']==after['optimizationFlags']
        old = {f.name: sha(f) for f in (archive/'generated').glob('*.pas')}
        new = {f.name: sha(f) for f in (out/'generated').glob('*.pas')}
        changed = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
        check=dict(kind=kind,profile=profile,options=options(archive),before=before,after=after,
                   changedGeneratedPas=changed,projectSha256=sha(base/'F401.mppar'))
        if kind=='hx711':
            if profile=='release':
                old_calls=calls(archive)
                assert len(old_calls)==450 and old_calls==calls(out)
                check['matchingDirectBL']=len(old_calls)
                assert changed==['MikroSysTickF401.pas']
            a,b=symbols(archive),symbols(out)
            check['addedSymbols']=sorted(b.keys()-a.keys())
            check['removedSymbols']=sorted(a.keys()-b.keys())
            check['sysInitFpuSpan']=[s['SYSTEM_$$_FPC_CPUINIT']-s['SYSTEM_$$_SYSINITFPU'] for s in (a,b)]
            check['threadvarShift']=b['FPC_THREADVAR_RELOCATE']-a['FPC_THREADVAR_RELOCATE']
        if profile == 'release' and kind != 'sram':
            assert ('main', 'UADXL345SOFT_$$_ADXL34SOTTINIT') in calls(out)
            check['withoutAdxlFix'] = check_unadapted_dma(kind, base, archive)
        checks.append(check)
        print(kind,profile,before['flashBytes'],after['flashBytes'])
    data=dict(hardwareAccessed=False,sourceHashes=hashes,checks=checks,
              archivedEvidence=dict(sramSamples=4,flashSamples=3,flashReadbacksIdentical=2))
    (WORK/'verified.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
