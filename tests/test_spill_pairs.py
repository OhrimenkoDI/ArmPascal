"""D193. Refuse mixed compilers before preparing test workspaces."""
import json
import unittest

from spill_comparison import ROOT, verify_pair


class SpillPairTests(unittest.TestCase):
    def setUp(self):
        old = json.loads((ROOT/'reports/spill-slots-20261213.json').read_bytes())
        new = json.loads((ROOT/'reports/spill-pair-d195-20261213.json').read_bytes())
        self.inputs = (new['export'], new['spillPatch'])
        stages = ('control','trial')
        self.old = {k:old[k]['STM32F401CC']['release']['compiler'] for k in stages}
        self.new = {k:new[k]['compiler'] for k in stages}

    def test_matched(self):
        for pair in (self.old,self.new):
            verify_pair(pair,*self.inputs)

    def test_crossed_reversed_or_missing(self):
        for pair in (dict(self.old,trial=self.new['trial']), dict(self.new,trial=self.old['trial']),
                     dict(control=self.new['trial'],trial=self.new['control']),
                     dict(self.new,control='0'*64),dict(control=self.old['control'])):
            with self.subTest(pair=pair), self.assertRaisesRegex(ValueError,'same recorded'):
                verify_pair(pair,*self.inputs)

    def test_export_and_patch(self):
        for inputs in (('0'*40,self.inputs[1]),(self.inputs[0],'0'*64)):
            with self.assertRaisesRegex(ValueError,'revision'):
                verify_pair(self.new,*inputs)


if __name__ == '__main__':
    unittest.main()
