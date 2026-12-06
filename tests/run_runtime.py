"""Execute heap/classes/exceptions/managed values in compact and full native RTL."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import apc
from compat.rtl import ensure_compact_rtl
from run_strings import execute


def main():
    backend = apc.backend()
    compact = ensure_compact_rtl(backend)
    marker = compact/'rtl-result.json'
    stamp = marker.stat().st_mtime_ns
    assert ensure_compact_rtl(backend) == compact and marker.stat().st_mtime_ns == stamp
    report = {'status':'running', 'hardwareTested':False, 'profiles':{}, 'cacheReuse':True}
    try:
        for label,rtl in [('full',ROOT/'fpc-arm/source/rtl/units/arm-embedded'),('compact',compact)]:
            for profile in ['debug','release']:
                out = ROOT/'build/runtime-tests'/label/profile
                cfg = {'root':ROOT,'name':'RuntimeProbe','source':ROOT/'tests/fixtures/RuntimeProbe.pp',
                       'output':out,'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
                       'rtl':rtl,'board':ROOT/'fpc-arm/board','unitPaths':[]}
                built = backend.build(cfg,profile)
                values,_,_ = execute(out,'RuntimeProbe',9,0x600D0007)
                assert values == [42,1,123,14,2,10,3,99,int(label=='full')], values
                report['profiles'][label+'-'+profile] = {'flashBytes':built['flashBytes'],
                    'ramBytes':built['staticRamBytes'],'values':values, 'flashWriteProtected':True}
                life_out = out/'lifecycle'
                life_cfg = dict(cfg,name='LifecycleProbe',source=ROOT/'tests/fixtures/LifecycleProbe.pp',output=life_out)
                backend.build(life_cfg,profile)
                life,_,_ = execute(life_out,'LifecycleProbe',3,0xDEADF00D,expect_halt=True)
                assert life == [0x12345678,0x42,0x600D0008], life
                report['profiles'][label+'-'+profile]['lifecycleValues'] = life
            # FPC must reject unavailable resources explicitly, not silently omit them.
            source = ROOT/'build/runtime-tests/ResourceProbe.pp'
            source.write_bytes(b"program ResourceProbe;\r\n{$mode objfpc}{$H-}\r\nresourcestring MessageText='Test';\r\nbegin while True do;end.\r\n")
            cfg = dict(cfg,name='ResourceProbe',source=source,output=ROOT/'build/runtime-tests'/label/'resources')
            try: backend.build(cfg,'release')
            except RuntimeError as exc:
                assert label=='compact' and 'resources' in str(exc).lower(), str(exc)
                report['compactResourceDiagnostic'] = str(exc)
            else: assert label=='full', 'Compact RTL silently accepted resourcestring'
        report['status'] = 'passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/runtime-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(json.dumps(report,indent=2))


if __name__ == '__main__': main()
