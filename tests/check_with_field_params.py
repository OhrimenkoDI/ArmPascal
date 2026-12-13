"""F401RC: grouped and separate value parameters hidden by WITH fields."""
import re
from check_with_called_names import ROOT, explicit_fields, probe, run

WORK=ROOT/'build/rc-1501'
CASES=('original','grouped','separate','mixed','explicit')
# In ABI order, each parameter shadows a field of a different width.
PARAMS={'Offset':'Guard','Lower':'ByteA','Upper':'CopyByte','First':'CopyHalf',
        'Second':'Chosen','BeforeWide':'Widened','AfterWide':'HalfA','Tag':'ByteB'}
LOCALS={'SavedByte':'WideA','SavedHalf':'WideB','SavedWide':'HalfB'}


def make_source(base,case):
    if case=='separate':
        base=base.replace(probe.GROUPED,probe.SEPARATE)
    mapping=dict(PARAMS) if case!='original' else {}
    if case in ('mixed','explicit'):
        mapping.update(LOCALS)
    for old,new in mapping.items():
        base=re.sub(r'\b'+old+r'\b',new,base)
    if case=='explicit':
        base=explicit_fields(base)
    return base.encode('ascii')


def check_generated(generated,case):
    assert ('Guard,ByteA,CopyByte:Word;' in generated)==(case in ('grouped','mixed','explicit'))
    assert ('Guard:Word;ByteA:Word;CopyByte:Word;' in generated)==(case=='separate')
    assert ('WideA:=Chosen;' in generated)==(case in ('mixed','explicit'))
    assert ('Capture(Chosen,CopyHalf,CopyByte,ByteA,HalfA,Widened);' in generated)==(case!='original')


def limits():
    from unittest.mock import patch
    import json
    import apc
    import compare_targets as native
    from compat.frontend import CompatibilityError
    from run_record_layout import observe
    from run_record_strings import native_values
    from test_with_field_params import LIMIT, BAD
    from check_with_called_names import digest, get_target

    target=get_target('STM32F401RC')
    metadata=WORK/'verified.json'
    report=json.loads(metadata.read_bytes())
    tests=report['limits']={}
    compiler=WORK/'native/compiler'
    expected=[65535,255,17,17]
    for case,args in {'literal':'$FFFF,$FF','variable':'X,Y',**BAD}.items():
        folder=WORK/'checks'/case
        folder.mkdir(parents=True,exist_ok=True)
        src=folder/'LimitScope.mpas'
        text=LIMIT.replace('ARGS',args)
        if case=='variable':
            text=text.replace('var Results:', 'var X:Word; Y:Byte; Results:')
            text=text.replace('  Store(X,Y);','  X:=65535; Y:=255; Store(X,Y);')
        src.write_bytes(text.replace('\n','\r\n').encode('ascii'))
        row=tests[case]=dict(sourceSha256=digest(src),args=args)
        for profile in ('debug','release'):
            out=folder/profile
            try:
                info=apc.build(src,[],out,profile,target=target.name)
            except CompatibilityError as error:
                assert case in BAD and (error.code,error.line,error.column)==('MP021',20,9)
                row[profile]=dict(code=error.code,line=error.line,column=error.column)
            else:
                assert case not in BAD
                values,stats=observe(out,src.stem,4,0x600D0085,target)
                assert values==expected and not stats['unalignedRamAccesses']
                row[profile]=dict(sha256=info['sha256'],values=values)
        if 'native' in report:
            with patch.object(native,'WORK',folder/'native'):
                try:
                    out,info=native.build_native(compiler,target,src,[])
                except RuntimeError as error:
                    rejected=re.findall(r'305\s+20/\d+\s+LimitScope.mpas\s+Argument is out of range "(-?\d+)" to "(word|byte)"',str(error))
                    assert case in BAD and sorted(kind for _,kind in rejected)==['byte','word']
                    row['mPARM']=dict(code=305,rejected={kind:int(n) for n,kind in rejected})
                else:
                    assert case not in BAD
                    values=native_values(out,info,target,compiler,src.stem,4,0x600D0085)
                    assert values==expected
                    row['mPARM']=dict(sha256=info['sha256'],values=values)
    metadata.write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':
    run(WORK,CASES,make_source,check_generated,script=__file__)
    limits()
