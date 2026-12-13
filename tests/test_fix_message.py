import json
import unittest
from apc import fix_message


class FixMessages(unittest.TestCase):
    def test_single_digest(self):
        line = fix_message({'id':'single', 'sha256':'a'*64})
        self.assertEqual(line, 'Applied explicit source fix: single ('+'a'*64+')')

    def test_multiple_inputs(self):
        values = {'z.pas':'1'*64, 'a.pas':'2'*64}
        line = fix_message({'id':'group', 'sha256':values})
        self.assertEqual(line, 'Applied explicit source fix: group ('+json.dumps(values,sort_keys=True)+')')
        self.assertEqual(list(values), ['z.pas','a.pas'])
