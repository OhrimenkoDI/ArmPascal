"""Atomic, opt-in public routine audit of mparm whole-unit replacements."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import apc
import test_external_contracts as sample
import test_public_contracts as public
from compat import armbuild, public_contracts
from test_mparm_external_contract import digest, read, strict

WORK = ROOT/'build/cc-1431'
SELECTED = ['--public-routine='+name for name in public.NAMES]


def options(cmd,extra):
    return [cmd[0],*extra,*cmd[1:]]


class Publication(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True,exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.api,self.out,self.cmd = public.prepare(self.root)
        self.marker = self.out/'build-result.json'

    def early(self,cmd,expected):
        with patch.object(armbuild,'build') as link, patch.object(apc,'_publish_result') as publish:
            err = sample.build(cmd,1)
            link.assert_not_called()
            publish.assert_not_called()
        self.assertIn(expected,err)
        self.assertFalse(self.marker.exists())
        return err

    def late(self,cmd,expected):
        stdout,stderr = StringIO(),StringIO()
        with patch.object(apc,'_publish_result') as publish, redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(apc.main(cmd),1)
            publish.assert_not_called()
        self.assertIn(expected,stderr.getvalue())
        self.assertNotIn('BUILD OK',stdout.getvalue())
        self.assertFalse(self.marker.exists())
        for ext in ('.elf','.bin','.hex'):
            self.assertFalse((self.out/('CheckBindings'+ext)).exists())
            self.assertTrue(list(self.out.glob('CheckBindings'+ext+'.*.invalid')))

    def test_default_and_rejected_unreachable(self):
        self.assertIn('MPARM005',sample.build(self.cmd,0))
        data = read(self.out)
        self.assertNotIn('publicContract',data)
        self.assertNotIn('publicContract',data['mparmInvocation']['vendorUnits'][0])
        self.late(options(self.cmd,['--all-public']),'reachable call target for Twice')

    def test_incompatible_options_retire_old_success(self):
        sample.build(options(self.cmd,SELECTED),0)
        self.early(options(strict(self.cmd),SELECTED),'MPARM001')
        self.assertTrue(list(self.out.glob('build-result.*.invalid')))
        for extra in (['--public-sha256','0'*64],['--all-public',*SELECTED],
                      ['--public-sha256','invalid',*SELECTED]):
            self.early(options(self.cmd,extra),'MPARM001')
        plain = sample.command(self.api[0],'release')[1]
        self.early(options(plain,SELECTED),'MPARM001')

    def test_external_remains_strict(self):
        self.early(strict(self.cmd),'EXTERNAL contract Storage.VendorSlot')
        for names in (['VendorSlot'],['Shared'],['Echo','echo'],['Unknown'],['No$SuchRoutine']):
            self.early(options(self.cmd,['--public-routine='+name for name in names]),'MP028')

    def test_preflight_location(self):
        sample.write(self.api[2],public.OWN.replace('Echo(X: Char):Char','Echo(X: Char):Byte'))
        err = self.early(options(self.cmd,SELECTED),'MP028')
        self.assertIn(str(self.api[2])+'(6,10)',err)
        self.assertIn('MPARM005',err)

    def test_explicit_pin_and_edited_provider(self):
        first = public_contracts.audit(*self.api,public.NAMES)
        pin = first['contractSha256']
        sample.write(self.api[2],public.OWN+'{edited}\n')
        self.early(options(self.cmd,[*SELECTED,'--public-sha256',pin]),'contract hash mismatch')
        self.assertIn('MPARM005',sample.build(options(self.cmd,SELECTED),0))
        self.assertNotEqual(read(self.out)['publicContract']['contractSha256'],pin)

    def test_extra_pld_uses_same_conditional_signature_on_replay(self):
        sample.write(self.api[2],public.OWN.replace('Echo(X: Char):Char',
                     'Echo(X: Char):{$IFDEF SafeFlag}Char{$ELSE}Byte{$ENDIF}'))
        pld = sample.write(self.root/'Extra.pld','SafeFlag\n')
        pin = public_contracts.audit(*self.api,['Echo'],defines_files=[pld])['contractSha256']
        cmd = options(self.cmd,['--public-routine=Echo','--public-sha256='+pin])
        cmd.insert(cmd.index('CheckBindings.mpas'),'Extra.pld')
        for repeat in (False,True):
            if repeat:
                cmd = ['mparm','--output',str(self.out),*driver['driverArguments'],'--',*driver['legacyArguments']]
            self.assertIn('MPARM005',sample.build(cmd,0))
            data = read(self.out)
            driver = data['mparmInvocation']
            self.assertEqual(data['publicContract']['contractSha256'],pin)
            self.assertIn('safeflag',data['publicContract']['flags'])
            self.assertEqual(data['publicContract']['flags'],data['preprocessing']['flags'])
        sample.write(pld,'OtherFlag\n')
        self.early(cmd,'MP028')

    def test_edit_excluded_source_after_link(self):
        link = armbuild.build

        def edit(*args,**kwargs):
            result = link(*args,**kwargs)
            sample.write(self.root/'Storage.mpas',public.DECL+'{edited}')
            return result

        with patch.object(armbuild,'build',edit):
            self.late(options(self.cmd,SELECTED),'MPARM006')

    def test_change_image_during_audit(self):
        artifacts = public_contracts._artifacts

        def change(*args):
            code = artifacts(*args)
            self.assertFalse(self.marker.exists())
            binary = self.out/'CheckBindings.bin'
            binary.write_bytes(binary.read_bytes()+b'?')
            return code

        with patch.object(public_contracts,'_artifacts',change):
            self.late(options(self.cmd,SELECTED),'input changed during audit')

    def test_only_one_complete_publication(self):
        real = apc._publish_result
        saw = []

        def observe(marker,result):
            self.assertFalse(marker.exists())
            self.assertEqual(set(result['publicContract']['linked']['callPaths']),set(public.NAMES))
            self.assertNotIn('markerSha256',result['publicContract']['linked'])
            saw.append(marker)
            real(marker,result)

        with patch.object(apc,'_publish_result',observe):
            sample.build(options(self.cmd,SELECTED),0)
        self.assertEqual(saw,[self.marker])
        data = read(self.out)
        checked = data['publicContract']
        self.assertFalse(checked['checkedBinaryABI'] or checked['checkedImplementation'] or checked['checkedExternal'])
        self.assertEqual(checked['omittedRoutines'],['Twice'])
        self.assertEqual(checked['excludedExternal'],['VendorSlot'])
        self.assertEqual(checked['linked']['imageSha256'],digest(self.out/'CheckBindings.bin'))


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    for target in ('STM32F401CC','STM32F401RC'):
        for profile in ('debug','release'):
            base = WORK/'neutral'/target/profile
            api,out,cmd = public.prepare(base,target,profile)
            all_public = profile=='debug'
            if all_public:
                main = base/'CheckBindings.mpas'
                sample.write(main,main.read_text().replace('Byte(Echo(Char($E3)))','Byte(Echo(Char($E3)))+Twice(3)'))
            wanted = None if all_public else public.NAMES
            initial = public_contracts.audit(*api,wanted)
            flags = ['--all-public'] if all_public else SELECTED
            cmd = options(cmd,[*flags,'--public-sha256='+initial['contractSha256']])
            for replay in (False,True):
                if replay:
                    previous = data['sha256'],driver['argumentsSha256']
                    cmd = ['mparm','--output',str(out),*driver['driverArguments'],'--',*driver['legacyArguments']]
                assert 'MPARM005' in sample.build(cmd,0)
                data = read(out)
                driver = data['mparmInvocation']
                if replay:
                    assert previous==(data['sha256'],driver['argumentsSha256'])
                assert data['target']==target and data['profile']==profile
                report = data['publicContract']
                assert report['contractSha256']==initial['contractSha256']
                check = public_contracts.audit(*api,wanted,expected=initial['contractSha256'],result=out/'build-result.json')
                assert check['linked'].pop('markerSha256')==digest(out/'build-result.json')
                assert json.loads(json.dumps(check))==report
                assert len(report['linked']['callPaths'])==(4 if all_public else 3)
                values,stats = execute_target(out,'CheckBindings',4,0x600D1340,get_target(target))
                assert values==[4,0x8002010E,0x8002000C,0xE9 if all_public else 0xE3] and not stats['mmio'],values
                rows.append(dict(target=target,profile=profile,replay=replay,values=values,
                                 linked=report['linked'],flash=data['flashBytes'],ram=data['staticRamBytes']))
    (WORK/'neutral/verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'neutral builds, including replay')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
