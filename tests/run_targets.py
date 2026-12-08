"""Cross-core regression: compiler/RTL, exact memory layout, types, strings, OOP and MMIO."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import apc
from compat.targets import TARGETS
from compat.rtl import ensure_compact_rtl, sha
from compat.armbuild import build as native_build
from arm_emulator import execute_target
from emulator_version import engine_info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=ROOT/'reports/target-tests.json')
    args = parser.parse_args()
    backend=apc.backend()
    type_expected=json.loads((ROOT/'reports/type-tests.json').read_text())['profiles']['release']['values']
    length_expected=json.loads((ROOT/'reports/length-oracle.json').read_text())['programs']['StringLengthProbe']['values']
    report={'status':'running','hardwareTested':False,'targets':{},'emulator':engine_info(),
            'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
            'limits':['MMIO is a width/order test on mock cells, not STM32 peripheral emulation',
                      'M0 instruction model stands in for M0+; no timing/cache/FPU/DMA claim',
                      'Two documented TypeProbe differences from MikroE remain unchanged'],
            'sourceSha256':{name:sha(ROOT/'tests/fixtures'/name) for name in
                ['TypeProbe.mpas','StringLengthProbe.mpas','CpuMmioProbe.mpas','LegacyCrcProbe.mpas','RuntimeProbe.pp','LifecycleProbe.pp']}}
    crc_expected=None
    try:
        architectures = sorted({target.arch for target in TARGETS.values()})
        rtls = {arch: ensure_compact_rtl(backend, arch) for arch in architectures}
        assert len(set(rtls.values())) == len(architectures)
        for arch,path in rtls.items():
            stamp=(path/'rtl-result.json').stat().st_mtime_ns
            assert ensure_compact_rtl(backend,arch)==path
            assert (path/'rtl-result.json').stat().st_mtime_ns==stamp
        report['rtlCaches']={arch:str(path) for arch,path in rtls.items()}
        for target in TARGETS.values():
            row={'profile':target.report(),'builds':{}}
            report['targets'][target.name]=row
            for profile in ['debug','release']:
                base=ROOT/'build/target-tests'/target.name/profile
                for name,count,marker,units,fixes,expected in [
                    ('TypeProbe',55,0x600D0002,[],[],type_expected),
                    ('StringLengthProbe',12,0x600D0009,[],[],length_expected),
                    ('CpuMmioProbe',2,0x600D0020,[],[],[0x12345678,0x87654321]),
                    ('LegacyCrcProbe',38,0x600D0004,[ROOT/'tests/fixtures/legacy/uCRC32.mpas'],['crc32-bounds'],crc_expected),
                ]:
                    out=base/name
                    built=apc.build(ROOT/'tests/fixtures'/(name+'.mpas'),units,out,profile,target=target.name,fixes=fixes)
                    values,stats=execute_target(out,name,count,marker,target)
                    if name=='LegacyCrcProbe' and crc_expected is None:
                        assert bytes(values[:9])==b'CBF43926\0'
                        crc_expected=values;expected=values
                    assert values==expected,(target.name,profile,name,values)
                    if name=='CpuMmioProbe':
                        assert [(m['operation'],m['bytes']) for m in stats['mmio']]==[('write',4),('read',4),('write',4),('read',4)],stats
                    row['builds'][profile+'-'+name]={'flashBytes':built['flashBytes'],'ramBytes':built['staticRamBytes'],
                                                   'sha256':built['sha256'],'matches':count,'execution':stats}
                for name,count,marker,expected,halt in [
                    ('RuntimeProbe',9,0x600D0007,[42,1,123,14,2,10,3,99,0],False),
                    ('LifecycleProbe',3,0xDEADF00D,[0x12345678,0x42,0x600D0008],True),
                ]:
                    out=base/name
                    cfg={'root':ROOT,'name':name,'source':ROOT/'tests/fixtures'/(name+'.pp'),
                         'output':out,'compiler':ROOT/'fpc-arm/source/compiler/ppcrossarm.exe',
                         'rtl':rtls[target.arch],'board':ROOT/'fpc-arm/board','unitPaths':[],'target':target.name}
                    with backend.project_lock(out):built=native_build(cfg,profile,backend)
                    values,stats=execute_target(out,name,count,marker,target,halt=halt)
                    assert values==expected,(target.name,profile,name,values)
                    row['builds'][profile+'-'+name]={'flashBytes':built['flashBytes'],'ramBytes':built['staticRamBytes'],
                                                   'sha256':built['sha256'],'matches':count,'execution':stats}
            print('TARGET PASSED',target.name,flush=True)
        # A rejected target must invalidate an old successful build marker.
        out=ROOT/'build/target-tests/STM32F401CC/release/StringLengthProbe'
        try:apc.build(ROOT/'tests/fixtures/StringLengthProbe.mpas',[],out,'release',target='unknown')
        except ValueError as exc:assert 'TARGET001' in str(exc)
        else:raise AssertionError('Unknown target accepted')
        assert not (out/'build-result.json').exists()
        report['unknownTargetInvalidatesMarker']=True
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        args.report.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(f'All {len(TARGETS)} targets passed Debug/Release core execution')


if __name__=='__main__':main()
