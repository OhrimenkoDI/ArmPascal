"""Record native Length semantics using a private compiler/library copy."""
import json
import compare_sizes as native


def main():
    root=native.ROOT
    native.WORK=root/'build/length-oracle'
    native.LIBRARIES.append('__Lib_String.emcl')
    compiler=native.prepare_native()
    report={'status':'running','hardwareTested':False,'target':'STM32G030F6_Experimental',
            'compilerSha256':native.sha(compiler/'mPARM.exe'),'programs':{}}
    try:
        for name,count,marker,expected in [
            ('StringLengthProbe',12,0x600D0009,[0,4,3,1,1,300,300,255,1,0,8,8]),
            ('StringLengthArithmeticProbe',2,0x600D0011,[0,0]),
        ]:
            source=root/'tests/fixtures'/(name+'.mpas')
            row=native.build_native(compiler,source,[],count,marker)
            assert row['values']==expected,(name,row['values'])
            row['probeSha256']=native.sha(source)
            report['programs'][name]=row
        report['librarySha256']={name:native.sha(compiler/'Uses/ST M0'/name) for name in native.LIBRARIES}
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (root/'reports/length-oracle.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print('Native Length oracle: 12 supported values, 2 arithmetic observations recorded')


if __name__=='__main__':main()
