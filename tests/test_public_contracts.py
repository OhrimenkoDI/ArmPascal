"""Whole-unit API checks, independent from EXTERNAL storage imports."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import test_external_contracts as sample
import test_external_uses as imports
from compat import public_contracts
from compat.public_contracts import audit
from test_mparm_external_contract import digest, read, strict

WORK = ROOT/'build/cc-1411'
NAMES = ['Update','Clear','Echo']
OWN = imports.PROVIDER.replace('implementation', """function Twice(X:Word):DWord;
implementation
function Twice(X:Word):DWord;
begin Result:=DWord(X)*2;end;""")
DECL = OWN.replace('var Shared:', 'var VendorSlot:Byte; external;\n    Shared:')


def prepare(folder,target='STM32F401CC',profile='release'):
    out, _ = imports.fixture(folder,target,profile)
    project = folder/'CheckBindings.mppar'
    provider = sample.write(folder/'own/Storage.mpas',OWN)
    sample.write(folder/'Storage.mpas',DECL)
    sample.write(project, project.read_text()+'[PLDS]\nFile0=Options.pld\n')
    sample.write(folder/'Options.pld','UseCounts\n')
    _, cmd = sample.command(project,profile,provider)
    return (project,'Storage.mpas',provider),out,[*cmd,'Helpers.mpas','OffsetUnit.mpas']


class PublicContracts(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True,exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args,self.out,self.cmd = prepare(self.root)

    def test_explicit_and_all(self):
        data = audit(*self.args,NAMES)
        self.assertEqual(data['omittedRoutines'],['Twice'])
        self.assertEqual(data['excludedExternal'],['VendorSlot'])
        self.assertFalse(data['checkedImplementation'] or data['checkedExternal'] or data['checkedBinaryABI'])
        self.assertIn('usecounts',data['flags'])
        whole = audit(*self.args)
        self.assertEqual(len(whole['matchedRoutines']),4)
        self.assertNotEqual(data['contractSha256'],whole['contractSha256'])
        err = sample.build(strict(self.cmd),1)
        self.assertIn('EXTERNAL contract Storage.VendorSlot',err)

    def test_invalid_selection(self):
        for names in ([],['Unknown'],['Shared'],['Echo','echo'],['VendorSlot'],['Echo$Byte']):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError,'MP028'):
                audit(*self.args,names)

    def test_exact_location_and_no_external_diagnostic(self):
        sample.write(self.args[2],OWN.replace('Echo(X: Char):Char','Echo(X: Char):Byte'))
        with self.assertRaisesRegex(ValueError,'Public routine contract Storage.Echo') as err:
            audit(*self.args,NAMES)
        self.assertIn(str(self.args[2])+'(6,10)',str(err.exception))
        self.assertNotIn('EXTERNAL',str(err.exception))

    def test_stale_and_modified_sources(self):
        digest_before = audit(*self.args,NAMES)['contractSha256']
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            audit(*self.args,['Echo'],expected=digest_before)
        for file in ('Storage.mpas','own/Storage.mpas','Helpers.mpas','Options.pld','CheckBindings.mpas'):
            path = self.root/file
            original = path.read_bytes()
            path.write_bytes(original+b'\r\n')
            with self.subTest(file=file), self.assertRaisesRegex(ValueError,'hash mismatch'):
                audit(*self.args,NAMES,expected=digest_before)
            path.write_bytes(original)

    def test_edit_during_comparison(self):
        actual = public_contracts.compare_routines

        def changed(*args):
            sample.write(self.root/'Storage.mpas',DECL+'{edited}')
            return actual(*args)

        with patch.object(public_contracts,'compare_routines',changed):
            with self.assertRaisesRegex(ValueError,'input changed during audit'):
                audit(*self.args,NAMES)

    def test_underlying_alias_taken_from_pld(self):
        helper = imports.HELPERS.replace('= Word;', '= {$IFDEF UseCounts}Word{$ELSE}Byte{$ENDIF};')
        sample.write(self.root/'Helpers.mpas',helper)
        for flag,expected in (('UseCounts','word'),('Other','byte')):
            sample.write(self.root/'Options.pld',flag+'\n')
            row, = audit(*self.args,['Update'])['matchedRoutines']
            self.assertEqual(row['shape'][1][0],('alias','helpers','tcount',expected))

    def test_cli_and_failure_stdout(self):
        project,old,own = self.args
        cmd = [sys.executable,'-B','-m','compat.public_contracts',str(project),
               '--exclude-unit',old,'--replacement',str(own)]
        ok = subprocess.run([*cmd,'--all-public'],cwd=ROOT,text=True,capture_output=True)
        self.assertEqual(ok.returncode,0,ok.stderr)
        self.assertEqual(len(json.loads(ok.stdout)['matchedRoutines']),4)
        bad = subprocess.run([*cmd,'--routine','VendorSlot'],cwd=ROOT,text=True,capture_output=True)
        self.assertEqual(bad.returncode,1)
        self.assertIn('Storage.mpas(2,5)',bad.stderr)
        self.assertEqual(bad.stdout,'')

    def test_artifacts_match_and_unlinked_routine_rejected(self):
        before = audit(*self.args,NAMES)
        all_before = audit(*self.args)
        self.assertIn('MPARM005',sample.build(self.cmd,0))
        marker = self.out/'build-result.json'
        with self.assertRaisesRegex(ValueError,'requires the preflight'):
            audit(*self.args,NAMES,result=marker)
        with self.assertRaisesRegex(ValueError,'reachable call target for Twice'):
            audit(*self.args,result=marker,expected=all_before['contractSha256'])
        for suffix, error in (('bin','image hash mismatch'),('disasm.txt','disassembly differs')):
            path = self.out/('CheckBindings.'+suffix)
            image = path.read_bytes()
            path.write_bytes(image+b'?')
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError,error):
                audit(*self.args,NAMES,result=marker,expected=before['contractSha256'])
            path.write_bytes(image)
        original = marker.read_bytes()
        meta = json.loads(original)
        meta['mparmInvocation']['resolvedInputs']['sources'][0]['sha256'] = '0'*64
        marker.write_bytes(json.dumps(meta).encode())
        with self.assertRaisesRegex(ValueError,'sources changed'):
            audit(*self.args,NAMES,result=marker,expected=before['contractSha256'])
        self.assertTrue(marker.exists())


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC','STM32F401RC'):
        for profile in ('debug','release'):
            args,out,cmd = prepare(WORK/'neutral'/target,target,profile)
            before = audit(*args,NAMES)
            assert 'MPARM005' in sample.build(cmd,0)
            marker = out/'build-result.json'
            stamp = digest(marker)
            after = audit(*args,NAMES,expected=before['contractSha256'],result=marker)
            linked = after['linked']
            assert set(linked['callPaths'])==set(NAMES)
            assert linked['elfSha256']==digest(out/'CheckBindings.elf')
            assert linked['markerSha256']==digest(marker)==stamp
            meta = read(out)
            assert meta['target']==target and meta['profile']==profile
            values,_ = execute_target(out,'CheckBindings',4,0x600D1340,get_target(target))
            assert values==[4,0x8002010E,0x8002000C,0xE3],values
            rows.append(dict(target=target,profile=profile,values=values,contract=after,
                             flash=meta['flashBytes'],ram=meta['staticRamBytes']))
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'neutral images')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
