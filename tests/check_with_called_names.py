"""F401RC: called parameter names versus caller locals, with an explicit Ptr^. control."""
from pathlib import Path
import json
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tmp/testdeps')]
from compat.targets import get_target
import apc
import check_with_peer_calls as calls
from check_with_stable import digest
from emulator_version import engine_info

WORK=ROOT/'build/rc-1441'
probe=calls.probe
NAME=probe.NAME


def make_source(base,case):
    if case!='unique':
        for i,name in enumerate(('Lower','First','BeforeWide','Tag','SavedByte','SavedHalf')):
            base=base.replace('Arg'+str(i),name)
    if case=='explicit':
        base=explicit_fields(base)
    return base.encode('ascii')


def explicit_fields(base):
    a=base.index('with Ptr^ do begin')
    b=base.index('  end;',a)
    body=base[a:b].replace('with Ptr^ do begin','begin')
    for field in probe.FIELDS:
        body=re.sub(r'\b'+field+r'\b','Ptr^.'+field,body)
    base=base[:a]+body+base[b:]
    return base


def compare_native(target,expected,work,cases):
    """Use only the retained local test copy. No installed IDE is needed."""
    from unittest.mock import patch
    import compare_targets as native
    from run_record_strings import native_values

    retained=ROOT/'build/ascii-tests/native/compiler'
    assert digest(retained/'mPARM.exe')=='b5b027f6c91563713b7965381d936e1c09806f03b9802ff341507bc74427c51d'
    with patch.object(native.sizes,'IDE',retained),patch.object(native,'WORK',work/'native'):
        compiler=native.prepare_native(target)
    result={}
    for case in cases:
        src=work/case/(NAME+'.mpas')
        with patch.object(native,'WORK',work/'native'/case):
            out,built=native.build_native(compiler,target,src,[],libraries=['__Lib_String.emcl'])
        actual=native_values(out,built,target,compiler,NAME,len(expected),probe.MARKER)
        assert actual==expected
        result[case]=dict(sha256=built['sha256'],flash=built['flashBinBytes'],checks=len(actual))
    assert len({r['sha256'] for r in result.values()})==1
    return result


def check_generated(generated,case):
    assert ('Capture(Lower,First:Byte;' in generated)==(case!='unique')


def run(work, cases, make_input, inspect, *, script=__file__):
    """Compare every WITH case with shared numerical and explicit-field controls."""
    if not __debug__:
        raise RuntimeError('Assertions required')
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--mparm-copy',action='store_true')
    args=parser.parse_args()
    samples,expected=calls.reference()
    target=get_target('STM32F401RC')
    files=[Path(__file__).resolve(),Path(script).resolve(),ROOT/'compat/records.py',ROOT/'compat/with_scopes.py',ROOT/'compat/ram_scopes.py',
           ROOT/'tests/check_with_peer_calls.py',ROOT/'tests/check_with_grouped_params.py',
           ROOT/'tests/check_with_extra_local.py',ROOT/'tests/check_with_stable.py',
           ROOT/'tests/compare_targets.py',ROOT/'fpc-arm/source/compiler/ppcrossarm.exe']
    base=calls.source_bytes(True,len(expected)).decode('ascii')
    rows={}
    for case in cases:
        folder=work/case
        folder.mkdir(parents=True,exist_ok=True)
        source=folder/(NAME+'.mpas')
        source.write_bytes(make_input(base,case))
        files.append(source)
        rows[case]={}
        for profile in ('debug','release'):
            out=folder/profile
            info=apc.build(source,[],out,profile,target=target.name)
            generated=(out/'generated'/(NAME+'.pas')).read_text()
            assert ('with Ptr^ do begin' in generated)==(case!='explicit')
            assert ('Ptr^.Guard:=17;' in generated)==(case=='explicit')
            inspect(generated,case)
            assert info['sha256']==digest(out/(NAME+'.bin'))
            owner=probe.observe(out,target,expected)
            helper=calls.trace(out,target,owner,samples)
            row=dict(sha256=info['sha256'],flash=info['flashBytes'],staticRam=info['staticRamBytes'],
                     owner=owner,helper=helper)
            rows[case][profile]=row
            print(case,profile,row['sha256'],owner['stackBytes'],helper['callSites'])
    for profile in ('debug','release'):
        assert len({rows[c][profile]['sha256'] for c in cases if c!='explicit'})==1
    report=dict(target=target.name,hardwareTested=False,engine=engine_info(),
                files={p.relative_to(ROOT).as_posix():digest(p) for p in files},
                arguments=probe.ARGUMENTS,helperArguments=samples,expected=expected,rows=rows)
    if args.mparm_copy:
        report['native']=compare_native(target,expected,work,cases)
    (work/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


def main():
    run(WORK,('unique','shared','explicit'),make_source,check_generated)


if __name__=='__main__':
    main()
