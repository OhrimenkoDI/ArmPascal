"""Classify native constant expression forms without changing original files."""
import json
import compare_targets as native
from run_record_strings import native_values
from compat.targets import TARGETS

def main():
    work=native.ROOT/'build/constant-form-investigation'
    native.WORK=work
    target=TARGETS['STM32G030F6']
    compiler=native.prepare_native(target)
    report={}
    expected=[[2,65,66,0],[3,65,66,67],[3,65,66,67],[1,13,0,85],None,[2,65,66,0],[2,65,66,0],[2,65,66,0]]
    for expr in ["'A'+'B'", "'A'+'BC'", "'AB'+'C'", "''+#13", "#13", "#65+#66", "''+#0+'AB'", "''+'A'+'B'"]:
        source=work/'input'/'ConstantFormProbe.mpas'
        source.parent.mkdir(parents=True,exist_ok=True)
        source.write_bytes(("program ConstantFormProbe; var Results:array[0..4]of dword; TextValue:string[8]; begin TextValue[0]:=85; TextValue[1]:=85; TextValue[2]:=85; TextValue:="+expr+"; Results[0]:=Length(TextValue); Results[1]:=TextValue[0]; Results[2]:=TextValue[1]; Results[3]:=TextValue[2]; Results[4]:=0x600D0032; while True do; end.\r\n").encode('ascii'))
        try:
            out,built=native.build_native(compiler,target,source,[],libraries=['__Lib_String.emcl'])
            values=native_values(out,built,target,compiler,source.stem,4,0x600D0032)
            report[expr]={'status':'accepted','values':values,'binSha256':built['sha256'],'inputs':built['inputHashes']}
        except RuntimeError as exc:
            report[expr]={'status':'rejected','diagnostic':str(exc)[-1200:]}
        report[expr]['probeSha256']=native.sizes.sha(source)
        report[expr]['compilerSha256']=native.sizes.sha(compiler/'mPARM.exe')
        print(expr,report[expr]['status'],report[expr].get('values'),flush=True)
    for row,wanted in zip(report.values(),expected):
        if wanted is None:
            assert row['status']=='rejected' and 'Incompatible types' in row['diagnostic'],row
        else:assert row['status']=='accepted' and row['values']==wanted,row
    (native.ROOT/'reports/constant-form-investigation.json').write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__':main()
