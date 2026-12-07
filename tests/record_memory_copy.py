"""Native memcpy return values, offsets and zero/small copy semantics."""
import json
import compare_targets as native
from run_record_strings import native_values
from compat.targets import TARGETS
from emulator_version import engine_info

ROOT=native.ROOT
WORK=ROOT/'build/memory-copy-oracle'
SIZES=[0,1,2,3,4,7,16,17]
MARKER=0x600D004A


def fnv(data):
    result=0x811c9dc5
    for value in data:result=((result^value)*0x1000193)&0xffffffff
    return result


def expected_values():
    source=bytes((i*13+7)&255 for i in range(32));result=[]
    for src in range(4):
        for dest in range(4):
            for count in SIZES:
                data=bytearray([165]*32);data[dest:dest+count]=source[src:src+count]
                result.append(fnv(data))
    return result+[fnv(source)]


def main():
    source=ROOT/'tests/fixtures/MemoryCopyProbe.mpas';expected=expected_values()
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{},
            'scope':'Native-only memcpy procedure, 4 source x4 destination alignments and eight lengths including zero. Whole source/destination hashes; using a return value must fail.'}
    try:
        native.WORK=WORK
        for target in TARGETS.values():
            compiler=native.prepare_native(target)
            out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,len(expected),MARKER)
            assert values==expected,(target.name,values,expected)
            report['targets'][target.name]={'values':values,'binSha256':built['sha256'],'inputs':built['inputHashes'],
                'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes']}
            misuse=WORK/'inputs/MemoryReturnMisuse.mpas';misuse.parent.mkdir(parents=True,exist_ok=True)
            misuse.write_bytes(b'program MemoryReturnMisuse;var CopyDstByte,CopySrcByte:byte;CopyReturnedPtr:^byte;begin CopyReturnedPtr:=memcpy(@CopyDstByte,@CopySrcByte,1);while True do;end.\r\n')
            try:native.build_native(compiler,target,misuse,[],libraries=['__Lib_String.emcl'])
            except RuntimeError as exc:
                assert 'Incompatible types ("procedure" to "pointer")' in str(exc),str(exc)
                report['targets'][target.name]['returnValueRejected']=True
            else:raise AssertionError('Native memcpy unexpectedly has a pointer result')
            print(target.name,'128 memcpy calls, 129 native observations matched; return-value use rejected',flush=True)
        report['status']='passed native observation'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/memory-copy-oracle.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
