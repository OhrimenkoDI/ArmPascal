"""F401RC constant calls. Re-evaluate retained old BIN files only when requested."""
import argparse
import json
from pathlib import Path
import re
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tmp/testdeps')]
import apc
import compare_targets as native
from check_with_called_names import digest
from compat.frontend import CompatibilityError
from compat.targets import get_target
from run_record_layout import observe
from run_record_strings import native_values
from test_argument_constants import SOURCE

WORK=ROOT/'build/rc-1511'
CASES={'ok':'$FFFF,255','overflow':'$1FFFF,257','negative':'-1,-1','expression':'65535+1, 255+1',
 'cast':'Word($1FFFF), Byte(257)','hex':'$FFFFFFFF,$FFFF','paren':'(65535+1), (255+1)',
 'mixed':'65535-1, 256-1','sum':'32768+32768,128+128','unary':'+65536,+256'}
EXPRESSIONS={'subzero':'0-1,0-1', 'intermediate':'65535+1-1, 255+1-1','large':'$FFFFFFFF+2, $FFFFFFFF+2','nested':'((65535)+1), ((255)+1)', 'signedzero':'-0,-0','signedmin':'-65536,-256','parent':'(65535+1)-1,(255+1)-1', 'mixedNeg':'1+(-2),1+(-2)'}
EXPECTED={'ok':[65535,255],'cast':[65535,1],'mixed':[65534,255],
          'intermediate':[65535,255],'signedzero':[0,0],'parent':[65535,255]}
BAD={'overflow':[131071,257],'negative':[-1,-1],'expression':[65536,256],
     'hex':[4294967295,65535],'paren':[65536,256],'sum':[65536,256],'unary':[65536,256],
     'subzero':[-1,-1],'large':[4294967297,4294967297],'nested':[65536,256],
     'signedmin':[-65536,-256],'mixedNeg':[-1,-1],'byte':[0,256]}
TARGET=get_target('STM32F401RC')
MARKER=0x600D0091


def execute(out,profile,sha,expected):
    assert digest(out/'SimpleCall.bin')==sha
    values,stats=observe(out,'SimpleCall',2,MARKER,TARGET,watch_symbols=('_$$_SAVE$',))
    assert values==expected and list(stats['watchedCalls'].values())==[1]
    assert not stats['unalignedRamAccesses']
    listing=(out/'SimpleCall.disasm.txt').read_text()
    name='P$SIMPLECALL_$$_SAVE$WORD$BYTE'
    body=listing.split('<'+name+'>:\n',1)[1].split('\n\n',1)[0]
    site,=re.findall(r'(?m)^\s*([0-9a-f]+):.*\bbl(?:\.w)?\s+\w+ <'+re.escape(name)+'>',listing)
    ops=('strh','strb','ldrh','ldrb') if profile=='debug' else ('str',)
    for op in ops:
        assert re.search(r'\b'+op+r'(?:\.w)?\s',body)
    return dict(sha256=sha,values=values,call=site)


def check_mikro(case,src,compiler):
    with patch.object(native,'WORK',src.parent/'native'):
        try:
            out,meta=native.build_native(compiler,TARGET,src,[])
        except RuntimeError as err:
            rejected=re.findall(r'305\s+9/\d+\s+SimpleCall\.mpas\s+Argument is out of range "(-?\d+)" to "(word|byte)"',str(err))
            actual={kind:int(n) for n,kind in rejected}
            assert actual=={k:n for k,n,b in zip(('word','byte'),BAD[case],(65535,255)) if not 0<=n<=b},err
            return dict(code=305,rejected=actual)
        values=native_values(out,meta,TARGET,compiler,src.stem,2,MARKER)
        assert values==EXPECTED[case]
        return dict(sha256=meta['sha256'],values=values)


def overload():
    # The untyped call is ambiguous in FPC. Let FPC select a typed overload.
    src=SOURCE.replace('procedure Save(W:Word;B:Byte);','procedure Save(W:Word;B:Byte); overload;')
    src=src.replace('begin\n  Save(ARGS);','''procedure Save(W,B:DWord); overload;
begin
  Results[0]:=W; Results[1]:=B;
end;
begin
  Save(DWord($1FFFF),DWord(257));''')
    folder=WORK/'typed-overload'
    folder.mkdir(parents=True,exist_ok=True)
    source=folder/'SimpleCall.mpas'
    source.write_bytes(src.replace('\n','\r\n').encode('ascii'))
    row=dict(sourceSha256=digest(source))
    symbol='P$SIMPLECALL_$$_SAVE$LONGWORD$LONGWORD'
    for profile in ('debug','release'):
        out=folder/profile
        meta=apc.build(source,[],out,profile,target=TARGET.name)
        values,stats=observe(out,source.stem,2,MARKER,TARGET,watch_symbols=('_$$_SAVE$',))
        assert values==[131071,257] and stats['watchedCalls']=={symbol:1}
        listing=(out/'SimpleCall.disasm.txt').read_text()
        site,=re.findall(r'(?m)^\s*([0-9a-f]+):.*\bbl(?:\.w)?\s+\w+ <'+re.escape(symbol)+'>',listing)
        row[profile]=dict(sha256=meta['sha256'],values=values,call=site,symbol=symbol)
    return row


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser=argparse.ArgumentParser()
    parser.add_argument('--mparm-copy',action='store_true')
    parser.add_argument('--before',action='store_true')
    args=parser.parse_args()
    files=[Path(__file__).resolve(),ROOT/'tests/test_argument_constants.py',
           ROOT/'compat/argument_constants.py',ROOT/'compat/frontend.py',
           ROOT/'fpc-arm/source/compiler/ppcrossarm.exe']
    if args.mparm_copy:
        retained=ROOT/'build/ascii-tests/native/compiler'
        assert digest(retained/'mPARM.exe')=='b5b027f6c91563713b7965381d936e1c09806f03b9802ff341507bc74427c51d'
        with patch.object(native.sizes,'IDE',retained),patch.object(native,'WORK',WORK/'native'):
            compiler=native.prepare_native(TARGET)
    rows={}
    for case,arguments in {**CASES,**EXPRESSIONS,'byte':'0,256'}.items():
        folder=WORK/'after'/case
        folder.mkdir(parents=True,exist_ok=True)
        src=folder/'SimpleCall.mpas'
        src.write_bytes(SOURCE.replace('ARGS',arguments).replace('\n','\r\n').encode('ascii'))
        row=rows[case]=dict(sourceSha256=digest(src),args=arguments)
        if args.mparm_copy:
            row['mPARM']=check_mikro(case,src,compiler)
        if args.before and case!='byte':
            archive=WORK/('before' if case in CASES else 'expr')/case
            assert digest(archive/src.name)==digest(src)
            before=row['before']={}
            prior=EXPECTED.get(case)
            if prior is None:
                w,b=BAD[case]
                prior=[w&65535,b&255]
            for profile in (('debug','release') if case in CASES else ('release',)):
                out=archive/profile
                sha=json.loads((out/'build-result.json').read_bytes())['sha256']
                before[profile]=execute(out,profile,sha,prior)
        for profile in ('debug','release'):
            out=folder/profile
            try:
                meta=apc.build(src,[],out,profile,target=TARGET.name)
            except CompatibilityError as err:
                assert case in BAD and (err.code,err.line,err.column)==('MP047',9,10 if case=='byte' else 8)
                row[profile]=dict(code=err.code,line=err.line,column=err.column,message=err.message)
            else:
                assert case in EXPECTED
                row[profile]=execute(out,profile,meta['sha256'],EXPECTED[case])
                if profile in row.get('before',{}):
                    assert row[profile]['sha256']==row['before'][profile]['sha256']
        print('checked',case,flush=True)
    report=dict(hardwareTested=False,target=TARGET.name,cases=rows,typedOverload=overload(),
                inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files})
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':
    main()
