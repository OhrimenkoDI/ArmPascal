"""Verify native const semantics, reject mutation, and execute CRC in read-only Flash."""
import json

import compare_sizes as sizes
from run_strings import execute

ROOT = sizes.ROOT


def main():
    sizes.WORK = ROOT/'build/constant-oracle'
    compiler = sizes.prepare_native()
    report = {'status':'running', 'hardwareTested':False, 'negativeCases':{}, 'profiles':{}}
    try:
        for name,body,diagnostic in [
                ('ConstAssign','A[0]:=3;', 'Constant cannot be assigned to'),
                ('ConstVar','Change(A[0]);', 'Constant argument cannot be passed by reference'),
                ('ConstInc','Inc(A[0]);', 'Constant cannot be assigned to')]:
            source = sizes.WORK/(name+'.mpas')
            text = ('program '+name+';\nconst A:array[0..1]of dword=(1,2);\n'
                    'procedure Change(var x:dword);begin x:=3;end;\nbegin '+body+' while True do;end.\n')
            source.write_bytes(text.replace('\n','\r\n').encode())
            try: sizes.build_native(compiler,source,[],0,0)
            except RuntimeError as exc:
                assert diagnostic in str(exc), str(exc)
            else: raise AssertionError('Native compiler allowed const mutation: '+name)
            row = {'mikroPascalDiagnostic':diagnostic,'fpc':{}}
            for profile in ['debug','release']:
                output = sizes.WORK/name/profile
                try: sizes.apc.build(source,[],output,profile)
                except RuntimeError as exc:
                    lines = [line for line in str(exc).splitlines() if 'Error:' in line]
                    assert any('const' in line.lower() for line in lines), lines
                    assert any(str(source)+'(4,' in line for line in lines), lines
                    assert not (output/'build-result.json').exists()
                    row['fpc'][profile] = lines
                else: raise AssertionError('ARM Pascal allowed const mutation: '+name)
            report['negativeCases'][name] = row
        source = ROOT/'tests/fixtures/LegacyCrcProbe.mpas'
        legacy = ROOT/'tests/fixtures/legacy/uCRC32.mpas'
        for profile in ['debug','release']:
            output = sizes.WORK/'crc'/profile
            built = sizes.apc.build(source,[legacy],output,profile)
            values,cpu,symbols = execute(output,source.stem,38,0x600D0004)
            address = symbols['TC_$UCRC32_$$_CRC32TABLE']
            assert 0x08000000 <= address and address+1024 <= 0x08008000
            assert bytes(values[:9]) == b'CBF43926\0'
            assert built['staticRamBytes'] <= 400, built
            # execute() maps Flash as read/execute only, including runtime startup.
            report['profiles'][profile] = {'flashBytes':built['flashBytes'],
                'ramBytes':built['staticRamBytes'], 'crcTableAddress':hex(address),
                'crcTableBytes':1024, 'flashWriteProtected':True}
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'; report['error'] = str(exc); raise
    finally:
        (ROOT/'reports/constant-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(json.dumps(report,indent=2))


if __name__ == '__main__': main()
