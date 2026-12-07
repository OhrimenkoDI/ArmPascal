"""Reproduce native G030 linker failure for a VAR Integer bit selector."""
import json
import compare_targets as native
from compat.targets import get_target

ROOT=native.ROOT;WORK=ROOT/'build/ram-parameter-investigation'


def main():
    text='''program NativeBitProbe;
var RamParamWord:integer;Results:array[0..2]of dword;
procedure Fold(var Param:integer);
begin Param.15:=1;Param.0:=0;Results[1]:=Param.15;end;
begin RamParamWord:=0;Fold(RamParamWord);Results[0]:=RamParamWord;Results[2]:=$600D0076;while true do;end.
'''
    source=WORK/'inputs/NativeBitProbe.mpas';source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    native.WORK=WORK/'native';target=get_target('STM32G030F6');compiler=native.prepare_native(target)
    result={'status':'running','target':target.name,'hardwareTested':False,'source':text,
        'sourceSha256':native.sizes.sha(source),'scriptSha256':native.sizes.sha(ROOT/'tests/investigate_ram_parameter.py'),
        'scope':'Minimal VAR Integer bit-15 native compile/link probe. This is not the reported TrackFind lifetime bug.',
        'modes':{}}
    device,folder,libs=native.native_config(target)
    result['compilerInputs']={str(p.relative_to(compiler)):native.sizes.sha(p) for p in [compiler/'mPARM.exe',compiler/'Defs'/(device+'.mpas'),compiler/'Defs'/(device+'.mlk'),*[compiler/'Uses'/folder/lib for lib in libs]]}
    try:
        for label,options in [('default',()),('O5-SSA',('-O11111115','-SSA'))]:
            native.WORK=WORK/label
            try:native.build_native(compiler,target,source,[],options=options)
            except RuntimeError as exc:
                assert 'bad argument allignment' in str(exc),str(exc)
                result['modes'][label]={'expectedLinkFailure':True,'diagnostic':'bad argument allignment','options':list(options)}
            else:raise AssertionError('Expected native VAR bit failure did not reproduce')
        result['status']='passed expected native failure'
    except Exception as exc:result['status']='failed';result['error']=str(exc);raise
    finally:(ROOT/'reports/ram-parameter-investigation.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('G030 VAR Integer bit-15 link failure reproduced: default and O5+SSA')


if __name__=='__main__':main()
