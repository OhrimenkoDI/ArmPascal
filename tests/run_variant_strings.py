"""Packed/variant record extensions with legacy string and Char storage."""
import json
from pathlib import Path
import compare_targets as native
from run_record_layout import observe
from emulator_version import engine_info
from compat.targets import TARGETS
import apc

ROOT=native.ROOT
WORK=ROOT/'build/variant-string-tests'
EXPECTED=[16,15,10,16,1,3,11,4,2,1,1,0x1122,2,65,0xCAFEBABE,99,5,
          0x4C4C4548,79,88,89,2,0,99,55,171,0x1122,0xCAFEBABE,0xCAFEBABE,
          0x22,88,2,79,0x4556,82,66,66,171,8]
MARKER=0x600D0052


def main():
    source=ROOT/'tests/fixtures/VariantStringProbe.mpas'
    units=[ROOT/'tests/fixtures/uVariantRecords.mpas']
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'scope':'ARM Pascal extensions, NOT mikroPascal syntax compatibility: packed scalar/string/Char fields, tagged/untagged nested variants, shared bytes, whole-record copy, imported VAR parameters. Tags are ordinary stored fields and are not changed automatically.',
            'probeHashes':{p.name:native.sizes.sha(p) for p in (source,*units)},
            'scriptHashes':{p.name:native.sizes.sha(p) for p in (Path(__file__),ROOT/'tests/run_record_layout.py')},
            'adapterHashes':{p.name:native.sizes.sha(p) for p in (ROOT/'compat/records.py',ROOT/'compat/packed.py',ROOT/'compat/frontend.py',ROOT/'compat/strings.py')},
            'targets':{}}
    raw={'VariantUnionValue':bytes([55,99,88,89,0,76,79,0,0,0]),
         'VariantPackedCopy':bytes.fromhex('ab22114142000000000000bebafeca')}
    try:
        for target in TARGETS.values():
            row={'profiles':{}};report['targets'][target.name]=row
            for profile in ['debug','release']:
                out=WORK/target.name/profile
                built=apc.build(source,units,out,profile,target=target.name)
                actual,stats=observe(out,source.stem,len(EXPECTED),MARKER,target,raw)
                assert actual==EXPECTED,(target.name,profile,actual,EXPECTED)
                row['profiles'][profile]={'values':actual,'binSha256':built['sha256'],
                    'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats}
            print(target.name,len(EXPECTED),'packed/variant string observations per profile',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/variant-string-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
