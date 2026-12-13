"""Audit --unit inputs separately from the retained project and whole-unit provider."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import test_external_contracts as sample
import test_external_uses as imports
import test_public_contracts as public
from compat import public_contracts
from test_mparm_external_contract import digest, read

WORK = ROOT/'build/cc-1421'


class Probe:
    def __init__(self, base, target='STM32F401CC'):
        project,old,own = sample.prepare(base,target,public.OWN)
        self.args = project,old.name,own,public.NAMES
        self.project,self.old,self.own = project,old,own
        self.original = project.read_bytes()
        sample.write(old,public.DECL)
        sample.write(base/'CheckBindings.mpas',imports.MAIN)
        helper = imports.HELPERS.replace('= Word;', '= {$IFDEF '+target+'}Word{$ELSE}Byte{$ENDIF};')
        self.helpers = sample.write(base/'source units/Helpers.mpas',helper)
        self.offset = sample.write(base/'source units/OffsetUnit.pas',imports.OFFSET)
        self.units = [self.helpers,self.offset]

    def audit(self,units=None,**options):
        return public_contracts.audit(*self.args,units=self.units if units is None else units,**options)

    def build(self,profile='release'):
        out,cmd = sample.command(self.project,profile,self.own)
        cmd[1:1] = ['--unit='+str(p) for p in self.units]
        assert 'MPARM005' in sample.build(cmd,0)
        return out


class PublicExtraUnits(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True,exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = Probe(self.root)

    def test_explicit_headers_and_direct_type(self):
        p = self.p
        contract = p.audit(iter(p.units))
        self.assertEqual(contract['extraUnits'],[dict(source=str(f),unit=f.stem,sha256=digest(f)) for f in p.units])
        self.assertEqual(contract['matchedRoutines'][0]['shape'],('function',(('alias','helpers','tcount','word'),),'dword'))
        self.assertEqual(contract['excludedExternal'],['VendorSlot'])
        self.assertEqual(p.project.read_bytes(),p.original)
        sample.write(p.helpers,imports.HELPERS.replace('unit Helpers;', 'unit Other;'))
        with self.assertRaisesRegex(ValueError,r'Helpers.mpas\(1,6\).*MP028: --unit declares Other'):
            p.audit()

    def test_missing_imports(self):
        for units,expected in (([],'helpers'),([self.p.helpers],'offsetunit')):
            with self.subTest(units=units), self.assertRaisesRegex(ValueError,'USES unit '+expected):
                self.p.audit(units)

    def test_conflicts_and_non_sources(self):
        p = self.p
        for path in (p.helpers,p.old,p.own,self.root/'CheckBindings.mpas',self.root/'Missing.pas',
                     sample.write(self.root/'Other.inc',imports.HELPERS),
                     sample.write(self.root/'Helpers.pas',imports.HELPERS)):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError,'MPARM006'):
                p.audit([*p.units,path])

    def test_hardlink_cannot_restore_excluded_unit(self):
        alias = self.root/'Alias.mpas'
        alias.hardlink_to(self.p.old)
        with self.assertRaisesRegex(ValueError,'reintroduces excluded unit'):
            self.p.audit([*self.p.units,alias])

    def test_order_and_search_bound_before_build(self):
        p = self.p
        digest_before = p.audit()['contractSha256']
        with self.assertRaisesRegex(ValueError,'contract hash mismatch'):
            p.audit(p.units[::-1],expected=digest_before)
        with self.assertRaisesRegex(ValueError,'contract hash mismatch'):
            p.audit(search=[self.root],expected=digest_before)
        sample.write(p.offset,imports.OFFSET+'{changed}')
        with self.assertRaisesRegex(ValueError,'contract hash mismatch'):
            p.audit(expected=digest_before)

    def test_edit_during_comparison(self):
        actual = public_contracts.compare_routines

        def changed(*args):
            sample.write(self.p.helpers,imports.HELPERS+'{changed}')
            return actual(*args)

        with patch.object(public_contracts,'compare_routines',changed):
            with self.assertRaisesRegex(ValueError,'input changed during audit: .*Helpers.mpas'):
                self.p.audit()

    def test_marker_tampering(self):
        p = self.p
        contract = p.audit()['contractSha256']
        out = p.build()
        marker = out/'build-result.json'
        raw = marker.read_bytes()
        for case, message in (('additional','additional Pascal sources differ'),
                              ('missing','extraUnits differ'), ('names','extraUnits differ'),
                              ('order','extraUnits differ'), ('sha256','extraUnits differ'),
                              ('resolved','sources changed'), ('hash','argument hash mismatch'),
                              ('replay','different --unit'), ('fix','source fix on contract dependency')):
            info = json.loads(raw)
            driver = info['mparmInvocation']
            if case == 'additional':
                info['legacyProject']['additionalSources'].reverse()
            elif case == 'missing':
                del driver['extraUnits']
            elif case == 'names':
                driver['extraUnits'][0]['unit']='Other'
            elif case == 'order':
                driver['extraUnits'].reverse()
            elif case == 'sha256':
                driver['extraUnits'][0]['sha256']='0'*64
            elif case == 'resolved':
                driver['resolvedInputs']['sources'][1]['sha256']='0'*64
            elif case == 'hash':
                driver['argumentsSha256']='0'*64
            elif case == 'replay':
                args = driver['driverArguments']
                i = args.index('--unit='+str(p.helpers))
                args[i:i+2] = args[i:i+2][::-1]
                replay = [*args,'--',*driver['legacyArguments']]
                driver['argumentsSha256']=sha256(json.dumps(replay,separators=(',',':')).encode('ascii')).hexdigest()
            else:
                info['sourceFixes']=[dict(source=str(p.offset))]
            marker.write_bytes(json.dumps(info).encode())
            stamp = digest(marker)
            with self.subTest(case=case), self.assertRaisesRegex(ValueError,message):
                p.audit(expected=contract,result=marker)
            self.assertEqual(digest(marker),stamp)
        marker.write_bytes(raw)

    def test_stale_build_detected_even_with_new_preflight(self):
        p = self.p
        out = p.build()
        sample.write(p.offset, imports.OFFSET+'{edited}')
        contract = p.audit()['contractSha256']
        with self.assertRaisesRegex(ValueError,'extraUnits differ'):
            p.audit(expected=contract,result=out/'build-result.json')


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC','STM32F401RC'):
        p = Probe(WORK/'neutral'/target,target)
        # A selected routine is reachable only through a supplementary caller.
        caller = sample.write(p.helpers.parent/'Facade.mpas',"""unit Facade;
uses Storage;
function ViaValue(X:Word):DWord;
implementation
function ViaValue(X:Word):DWord;
begin Result:=Update(X); end;
end.
""")
        p.units.append(caller)
        main = imports.MAIN.replace('uses Storage;', 'uses Storage, Facade;').replace('Update(', 'ViaValue(')
        sample.write(p.project.parent/'CheckBindings.mpas',main)
        for profile in ('debug','release'):
            contract = p.audit()
            out = p.build(profile)
            for replay in (False,True):
                if replay:
                    cmd = ['mparm','--output',str(out),*driver['driverArguments'],'--',*driver['legacyArguments']]
                    original = data['sha256'],driver['argumentsSha256']
                    assert 'MPARM005' in sample.build(cmd,0)
                data = read(out)
                driver = data['mparmInvocation']
                if replay:
                    assert original == (data['sha256'],driver['argumentsSha256'])
                assert p.project.read_bytes()==p.original
                assert data['target']==target and data['profile']==profile
                assert driver['positionalSources']==['CheckBindings.mpas','Storage.mpas']
                assert driver['extraUnits']==contract['extraUnits']
                marker = out/'build-result.json'
                after = p.audit(result=marker,expected=contract['contractSha256'])
                linked = after.pop('linked')
                assert after==contract and linked['argumentsSha256']==driver['argumentsSha256']
                assert set(linked['callPaths'])==set(public.NAMES)
                via = linked['callPaths']['Update']
                assert len(via)==3 and via[1]=='FACADE_$$_VIAVALUE$WORD$$LONGWORD',via
                listing = (out/'CheckBindings.disasm.txt').read_text('ascii')
                for symbol in ('FACADE_$$_VIAVALUE$WORD$$LONGWORD','STORAGE_$$_UPDATE$WORD$$LONGWORD','HELPERS_$$_AMOUNT$WORD$$LONGWORD',
                               'OFFSETUNIT_$$_OFFSET$$WORD','STORAGE_$$_ECHO$CHAR$$CHAR','STORAGE_$$_CLEAR'):
                    assert len(re.findall(r'\bbl\s+\w+ <'+re.escape(symbol)+'>',listing))==1,symbol
                values,stats = execute_target(out,'CheckBindings',4,0x600D1340,get_target(target))
                assert values==[4,0x8002010E,0x8002000C,0xE3] and not stats['mmio'],values
                rows.append(dict(target=target,profile=profile,replay=replay,values=values,
                                 contract=contract['contractSha256'],linked=linked,
                                 flash=data['flashBytes'],ram=data['staticRamBytes']))
    (WORK/'neutral/verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'neutral builds, including replay')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
