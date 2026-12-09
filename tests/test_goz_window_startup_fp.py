"""Check the W7 startup math fold's exact source and build constraints."""

from pathlib import Path
import unittest
from unittest.mock import patch

from build_goz_window import SNAPSHOT
from compat import goz_window_startup_fp as fold
from compat.project import build_inputs, read_source


class GoZWindowStartupFpTests(unittest.TestCase):
    def test_pinned_source_replaces_only_the_startup_math_and_preserves_positions(self):
        paths,_,_,_ = build_inputs(SNAPSHOT/'GOZWindow.mppar')
        texts = [read_source(path)[0] for path in paths]
        edits, applied = {},[]
        fold.plan(paths,texts,edits,applied)
        self.assertEqual(list(edits),[paths[0]])
        start,end,replacement = edits[paths[0]][0]
        self.assertEqual(len(replacement),end-start)
        source = texts[0]
        self.assertEqual([len(line) for line in source[start:end].splitlines()],
                         [len(line) for line in replacement.splitlines()])
        self.assertEqual(''.join(replacement.split()),'GozWindowInitFP(a,n,cosa,sina,rescosa,ressina,res,b);')
        self.assertIn('Ether_Init',source[end:])
        self.assertEqual(applied[0]['stage'],'before-preprocess')
        texts[0] = texts[0].replace('a:=30.0*deg','a:=31.0*deg')
        with self.assertRaisesRegex(ValueError,'exact archived GOZWindow'):
            fold.plan(paths,texts,{},[])

    def test_build_constraints_and_non_default_pairing(self):
        root = Path(__file__).resolve().parents[1]
        paths,_,_,project = build_inputs(SNAPSHOT/'GOZWindow.mppar')
        project['additionalSources'] = []
        parameters = dict(applied=[{'id':fold.FIX},{'id':'goz-window-atan2'}],
                          libraries=[fold.LIBRARY,'pow-goz-f767'],target=fold.TARGET,fpu=fold.FPU,
                          flags=fold.FLAGS,project=project,rtl_fingerprint=fold.RTL_FINGERPRINT)
        fold.verify_build(root,**parameters)
        fold.verify_build(root,**{**parameters,'applied':[],'libraries':[],'project':None})
        for changed in ({'libraries':[]},{'fpu':'SOFT'},{'target':'STM32F401RC'},
                        {'flags':{'w8'}},{'rtl_fingerprint':'other'},{'project':None},
                        {'project':{**project,'sources':paths[1:]}},{'applied':[{'id':fold.FIX}]}):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError,'FIX001'):
                fold.verify_build(root,**{**parameters,**changed})
        with patch.object(fold,'digest',return_value='wrong'), self.assertRaisesRegex(ValueError,'pinned math runtime'):
            fold.verify_build(root,**parameters)


if __name__=='__main__':
    unittest.main()
