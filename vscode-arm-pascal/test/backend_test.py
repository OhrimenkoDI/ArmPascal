"""Checks failure handling and safety bounds without touching a programmer."""
from pathlib import Path
import importlib.util
import json
import runpy
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('backend',ROOT/'vscode-arm-pascal/backend/arm_pascal.py')
backend=importlib.util.module_from_spec(spec); spec.loader.exec_module(backend)

class BackendTests(unittest.TestCase):
    def test_project_and_paths(self):
        cfg=backend.load_project(ROOT/'arm-pascal.json')
        self.assertTrue(cfg['source'].is_file())
        conf=backend.debug_config(cfg)
        self.assertEqual(conf['runToEntryPoint'],'PASCALMAIN')
        self.assertIn('compare-sections',conf['overrideLaunchCommands'])

    def test_lock_prevents_concurrent_build(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as tmp:
            with backend.project_lock(Path(tmp)):
                with self.assertRaisesRegex(RuntimeError,'Another build'):
                    with backend.project_lock(Path(tmp)): pass
            with backend.project_lock(Path(tmp)): pass

    def test_error_path(self):
        cfg=backend.load_project(ROOT/'arm-pascal.json')
        output=backend.normalize_errors('OopBlink.pp(12,7) Error: test\n',cfg)
        self.assertEqual(output,str(cfg['source'])+'(12,7) Error: test\n')

    def test_reject_invalid_target_or_output(self):
        base=json.loads((ROOT/'arm-pascal.json').read_text())
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as tmp:
            p=Path(tmp)/'arm-pascal.json'
            for change in ({'target':'STM32H743'}, {'name':'bad;name'}, {'output':'.'}, {'output':'../outside'}):
                p.write_text(json.dumps({**base,**change}))
                with self.assertRaises(ValueError): backend.load_project(p)

class StatisticsTests(unittest.TestCase):
    def test_fixed_reservations_use_physical_ranges_without_charging_linker_ram(self):
        statistic = runpy.run_path(str(ROOT/'vscode-arm-pascal/backend/build_statistics.py'))
        allocation = {'address':0x20001000,'bytes':32}
        report = {'elf':'Fixture.elf','profile':'debug','target':'STM32F767ZI',
                  'targetProfile':{'ram_base':0x20020000,'ram_bytes':512},
                  'staticRamBytes':16,'flashBytes':128,'sha256':'0'*64,
                  'fixedDTCMStorage':allocation,
                  'fixedDTCMRecord':{'address':0x20001004,'bytes':16},
                  'fixedUART2RxDMABuffer':{'address':0x20000FF0,'bytes':8,'transferBytes':7},
                  'fixedUART5RxDMABuffer':{'address':0x20001018,'bytes':16,'transferBytes':15}}

        def run(tool, option, *args):
            if (tool,option)==('objdump','-h'):
                return '  0 .text 00000080 08000000 08000000 00000000 2**2\n  ALLOC, LOAD, CODE'
            return ''

        data = statistic['extract'](report,run)
        memory = data['memory']
        self.assertEqual(memory['ramStatic'],16)
        self.assertEqual(memory['ramAvailable'],496)
        self.assertEqual(memory['fixedRamReserved'],48)
        self.assertEqual(memory['fixedDTCMRecord'],report['fixedDTCMRecord'])
        self.assertEqual(memory['fixedRamReservations'],[
            {'name':'UART2 RX DMA buffer','address':0x20000FF0,'bytes':8},
            {'name':'Fixed DTCM storage',**allocation},
            {'name':'UART5 RX DMA buffer','address':0x20001018,'bytes':16}])
        rendered = statistic['markdown'](data)
        self.assertIn('48 bytes',rendered)
        self.assertIn('Fixed DTCM record occupies **16 bytes at 0x20001004**',rendered)
        for key in ('fixedDTCMStorage','fixedUART2RxDMABuffer','fixedUART5RxDMABuffer'):
            del report[key]
        old_shape = statistic['extract'](report,run)
        self.assertEqual(old_shape['memory']['fixedRamReserved'],16)
        self.assertEqual(len(old_shape['memory']['fixedRamReservations']),1)
        self.assertEqual(statistic['markdown'](old_shape).count('Fixed DTCM record occupies'),1)
        del report['fixedDTCMRecord']
        empty = statistic['extract'](report,run)
        self.assertEqual(empty['memory']['fixedRamReserved'],0)
        self.assertNotIn('Fixed RAM reservations',statistic['markdown'](empty))


if __name__=='__main__': unittest.main()
