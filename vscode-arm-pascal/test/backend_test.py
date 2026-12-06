"""Checks failure handling and safety bounds without touching a programmer."""
from pathlib import Path
import importlib.util
import json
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

if __name__=='__main__': unittest.main()
