"""Compile copied legacy constant includes and nested fixtures against native ARM."""
import json
from pathlib import Path
import re
import shutil

import compare_sizes as sizes
from arm_emulator import execute_target
from emulator_version import engine_info
import apc
from compat.targets import TARGETS
from compat.project import read_source
from compat.corpus import verify_snapshot,sha

ROOT=sizes.ROOT
WORK=ROOT/'build/include-tests'
MARKER=0x600D0022


def write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))


def main():
    dependencies=json.loads((ROOT/'reports/include-dependencies.json').read_text(encoding='utf-8'))
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'dependencyReportSha256':sha(ROOT/'reports/include-dependencies.json'),'cases':{}}
    try:
        cases=[]
        for i,row in enumerate(dependencies['directories']):
            directory=Path(row['snapshot']);verify_snapshot(directory)
            names=[];expected=[]
            for name in ['iCompile.inc','iMessage.inc']:
                text=read_source(directory/name)[0]
                constants=re.findall(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\$[0-9A-Fa-f]+|[0-9]+)\s*;',text,re.M)
                assert constants
                names.extend(n for n,v in constants)
                expected.extend(int(v[1:],16) if v.startswith('$') else int(v) for n,v in constants)
            assert len(names)==len(set(n.lower() for n in names))
            cases.append(('legacy-'+str(i),directory,['iCompile.inc','iMessage.inc'],names,expected))
        own=WORK/'nested-fixture'
        write(own/'nested/inner values.inc','const InnerValue = 7; // EOF comment')
        write(own/'outer.inc','{$DEFINE ChildFlag}\n{$I "nested/inner values.inc"}\nconst OuterValue = 8;\n')
        cases.append(('nested',own,['outer.inc'],['InnerValue','OuterValue','FlagValue'],[7,8,9]))
        sizes.WORK=WORK/'native';compiler=sizes.prepare_native()
        report['nativeCompilerSha256']=sha(compiler/'mPARM.exe')
        report['fpcCompilerSha256']=sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')
        for label,directory,includes,names,expected in cases:
            count=len(expected)
            source=WORK/'sources'/label/'IncludeProbe.mpas'
            code='program IncludeProbe;\n'+''.join('{$include '+name+'}\n' for name in includes)
            if label=='nested':code+='{$IFDEF ChildFlag}const FlagValue=9;{$ELSE}const FlagValue=99;{$ENDIF}\n'
            code+=f'var Results: array[0..{count}] of dword;\nbegin\n'
            code+=''.join(f'  Results[{i}] := {name};\n' for i,name in enumerate(names))
            code+=f'  Results[{count}] := 0x{MARKER:08X};\n  while True do;\nend.\n'
            write(source,code)
            sizes.WORK=WORK/'native'/label
            native_out=sizes.WORK/'IncludeProbe/mikroPascal'
            for p in directory.rglob('*.inc'):
                dest=native_out/p.relative_to(directory);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
            native=sizes.build_native(compiler,source,[],count,MARKER)
            assert native['values']==expected,(label,native['values'])
            row={'constants':count,'nativeValues':native['values'],'nativeBinSha256':native['sha256'],
                 'sourceSha256':sha(source),'includeHashes':{p.relative_to(directory).as_posix():sha(p) for p in directory.rglob('*.inc')},'targets':{}}
            report['cases'][label]=row
            for target in TARGETS.values():
                row['targets'][target.name]={}
                for profile in ['debug','release']:
                    out=WORK/label/target.name/profile
                    built=apc.build(source,[],out,profile,target=target.name,include_dirs=[directory])
                    values,stats=execute_target(out,'IncludeProbe',count,MARKER,target)
                    assert values==expected,(label,target.name,profile,values)
                    row['targets'][target.name][profile]={'matches':count,'flashBytes':built['flashBytes'],
                                                        'ramBytes':built['staticRamBytes'],'sha256':built['sha256']}
            print('INCLUDES PASSED',label,count,flush=True)
        # Diagnostics must point to the included source, both frontend and FPC errors.
        negative=WORK/'negative';write(negative/'Main.mpas','program Main;\n{$I bad.inc}\nbegin while True do;end.\n')
        for content,code,line in [('const\n Bad = MissingSymbol;\n','Identifier not found',2),
                                  ("const\n Bad = 'unsupported text';\n",'MP001',2)]:
            write(negative/'bad.inc',content)
            try:apc.build(negative/'Main.mpas',[],WORK/'negative-build','release')
            except (ValueError,RuntimeError) as exc:
                assert str(negative/'bad.inc')+f'({line},' in str(exc),str(exc)
                assert code.lower() in str(exc).lower(),str(exc)
            else:raise AssertionError('Invalid included source accepted')
        report['includedFrontendAndCompilerDiagnostics']='passed'
        # FPC columns are UTF-8 byte positions; old CP1251 comments use one byte per letter.
        content='const\r\n {Привет} Bad = MissingSymbol;\r\n'
        (negative/'bad.inc').write_bytes(content.encode('cp1251'))
        column=content.splitlines()[1].index('MissingSymbol')+1
        try:apc.build(negative/'Main.mpas',[],WORK/'unicode-map','release')
        except RuntimeError as exc:
            assert str(negative/'bad.inc')+f'(2,{column})' in str(exc),str(exc)
        else:raise AssertionError('MissingSymbol unexpectedly compiled')
        report['cp1251CommentDiagnosticColumn']=column
        for row in dependencies['directories']:verify_snapshot(Path(row['snapshot']))
        report['immutableIncludeSnapshots']='passed'
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/include-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
