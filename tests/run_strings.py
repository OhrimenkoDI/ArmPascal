"""Execute string layout and unchanged legacy CRC code on ARM, never flash."""
from pathlib import Path
import hashlib
import json
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'tmp/testdeps'))
import apc
from unicorn import (Uc, UcError, UC_ERR_READ_UNMAPPED, UC_ARCH_ARM, UC_MODE_THUMB,
                     UC_MODE_MCLASS, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_READ_UNMAPPED,
                     UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR, UC_ARM_REG_PC


def execute(output, name, count, marker, expect_halt=False, expect_legacy_overread=False, configure=None):
    symbols = {p[2]: int(p[0], 16) for line in (output/(name+'.symbols.txt')).read_text().splitlines()
               if len(p := line.split()) == 3}
    addresses = [v for k, v in symbols.items() if k.endswith('_$$_RESULTS')]
    assert len(addresses) == 1
    result_address = addresses[0]
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for base, size in [(0x08000000, 0x10000), (0x20000000, 0x2000),
                       (0x40021000, 0x1000), (0xE000E000, 0x2000)]:
        cpu.mem_map(base, size)
    image = (output/(name+'.bin')).read_bytes()
    cpu.mem_write(0x08000000, image)
    cpu.mem_protect(0x08000000, 0x10000, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_write(0x20000000, b'\xa5'*0x2000)
    sp, reset = struct.unpack('<II', image[:8])
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    done = []
    def observe(uc, access, addr, size, value, user):
        if addr == result_address+count*4 and value == marker:
            done.append(True)
            uc.emu_stop()
    cpu.hook_add(UC_HOOK_MEM_WRITE, observe)
    faults = []
    def invalid_read(uc, access, address, size, value, user):
        faults.append(address)
        return False
    cpu.hook_add(UC_HOOK_MEM_READ_UNMAPPED, invalid_read)
    stop = symbols['_haltproc'] if expect_halt else 0
    if configure is not None: configure(cpu, symbols)
    try:
        cpu.emu_start(reset, stop, count=500000)
    except UcError as exc:
        if not expect_legacy_overread: raise
        assert exc.errno == UC_ERR_READ_UNMAPPED and faults == [0x20002000], (exc, faults)
    if expect_legacy_overread:
        assert not done and faults == [0x20002000], 'Legacy zero-count defect changed: investigate, do not silently approve'
    elif expect_halt:
        assert not done and cpu.reg_read(UC_ARM_REG_PC) == stop, 'Expected checked runtime failure'
    else: assert done, name+' did not complete'
    return list(struct.unpack('<'+str(count)+'I', cpu.mem_read(result_address, count*4))), cpu, symbols


def main():
    reference = json.loads((ROOT/'reports/string-oracle.json').read_text())
    source = ROOT/'tests/fixtures/StringProbe.mpas'
    assert reference['status'] == 'passed' and len(reference['values']) == 34
    assert hashlib.sha256(source.read_bytes()).hexdigest() == reference['probeSha256']
    legacy = ROOT/'tests/fixtures/legacy/uCRC32.mpas'
    manifest = json.loads((ROOT/'tests/fixtures/legacy/manifest.json').read_text())
    expected_hash = next(x['sha256'] for x in manifest if x['file'] == legacy.name)
    assert hashlib.sha256(legacy.read_bytes()).hexdigest() == expected_hash
    report = {'status': 'running', 'hardwareTested': False, 'profiles': {},
              'compilerReferenceSha256': reference['compilerSha256'],
              'probeSha256': reference['probeSha256'], 'legacySourceSha256': expected_hash,
              'knownLegacyIssues': ['CalcCRC32st(count=0, NeedTestCRC32=True) reads beyond input; original source is unchanged']}
    try:
        for profile in ['debug', 'release']:
            output = ROOT/'build'/('strings-'+profile)
            apc.build(source, [], output, profile)
            values, _, _ = execute(output, 'StringProbe', 34, 0x600D0003)
            assert values == reference['values'], [(i,a,b) for i,(a,b) in enumerate(zip(reference['values'],values)) if a!=b]
            output = ROOT/'build'/('legacy-crc-'+profile)
            apc.build(ROOT/'tests/fixtures/LegacyCrcProbe.mpas', [legacy], output, profile)
            crc, _, _ = execute(output, 'LegacyCrcProbe', 38, 0x600D0004)
            assert bytes(crc[:9]) == b'CBF43926\0', crc[:9]
            assert bytes(crc[9:18]) == b'FFFFFFFF\0'
            assert crc[18] == zlib.crc32(struct.pack('<f', 1.5))
            assert crc[19] == zlib.crc32(struct.pack('<I', 0x12345678))
            binary_crc = f'{zlib.crc32(bytes([0,255,128,1])):08X}'.encode()+b'\0'
            assert bytes(crc[20:29]) == binary_crc
            assert bytes(crc[29:38]) == b'FFFFFFFF\0'
            empty_source = ROOT/'build/string-bound-input/EmptyCrcProbe.mpas'
            empty_source.parent.mkdir(parents=True, exist_ok=True)
            empty_text = (ROOT/'tests/fixtures/LegacyCrcProbe.mpas').read_text().replace(
                'CalcCRC32st(Payload, HexOutput, 9, True);', 'CalcCRC32st(Payload, HexOutput, 0, True);')
            empty_source.write_bytes(empty_text.replace('\n','\r\n').encode())
            empty_output = ROOT/'build'/('empty-crc-'+profile)
            apc.build(empty_source, [legacy], empty_output, profile)
            execute(empty_output, 'LegacyCrcProbe', 38, 0x600D0004, expect_legacy_overread=True)
            checked_failures = []
            for label, body in [
                    ('copy_overflow', "InputText := 'ABCDE'; CheckedCopy(Dest,InputText);"),
                    ('unterminated_source', 'for i:=0 to 8 do InputText[i]:=65; CheckedCopy(Dest,InputText);'),
                    ('hex_overflow', 'CheckedHex(Dest);')]:
                # Inputs and images are generated only under repository/build.
                bad = ROOT/'build/string-bound-input'/(label+'.mpas')
                bad.parent.mkdir(parents=True, exist_ok=True)
                text = '''program StringBoundsProbe;
var Results:array[0..1]of dword;
    Dest:string[2]; InputText:string[8]; i:word;
procedure CheckedCopy(var Target,Source:string);
begin Target:=Source; end;
procedure CheckedHex(var Target:string);
begin LongWordToHex(0x12345678,Target); end;
begin
  Dest[0]:=88; Dest[1]:=89; Dest[2]:=90;
  Results[0]:=123;
  '''+body+'''
  Results[1]:=0x600D0005;
  while True do;
end.
'''
                bad.write_bytes(text.replace('\n','\r\n').encode())
                target = ROOT/'build'/('string-bound-'+label+'-'+profile)
                apc.build(bad, [], target, profile)
                result, cpu, symbols = execute(target, 'StringBoundsProbe', 1, 0x600D0005, expect_halt=True)
                assert result == [123]
                address = next(v for k,v in symbols.items() if k.endswith('_$$_DEST'))
                assert bytes(cpu.mem_read(address,3)) == b'XYZ', 'Failure partially overwrote destination'
                checked_failures.append(label)
            report['profiles'][profile] = {'status': 'passed', 'stringComparisons': len(values),
                'crc32Text': 'CBF43926', 'crc32Real': hex(crc[18]), 'crc32DWord': hex(crc[19]),
                'crc32BinaryWithZero': binary_crc[:-1].decode(), 'disabledCrc': 'FFFFFFFF',
                'stringValues': values, 'checkedRuntimeFailures': checked_failures,
                'legacyEmptyCrc': 'known unsafe read reproduced, not a compatibility pass'}
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'; report['error'] = str(exc)
        raise
    finally:
        (ROOT/'reports/string-tests.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
