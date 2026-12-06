from pathlib import Path
import tempfile
import unittest
from compat.fixes import plan_fixes
from compat.frontend import translate, original_location
from compat.project import read_source

LEGACY = Path(__file__).resolve().parent/'fixtures/legacy/uCRC32.mpas'


class SourceFixTests(unittest.TestCase):
    def test_exact_fix_preserves_source_map(self):
        source = read_source(LEGACY)[0]
        edits, applied = plan_fixes([LEGACY],[source],['crc32-bounds'])
        generated,mapping = translate(source,extra_edits=edits[LEGACY])
        self.assertIn('if count <> 0 then for',generated)
        self.assertEqual(applied[0]['id'],'crc32-bounds')
        needle = 'lCRC32:=not lCRC32'
        before,after = source.index(needle),generated.index(needle)
        line,column = generated[:after].count('\n')+1,after-generated.rfind('\n',0,after)
        self.assertEqual(original_location(mapping,line,column),
                         (source[:before].count('\n')+1,before-source.rfind('\n',0,before)))

    def test_no_fix_is_implicit(self):
        source=read_source(LEGACY)[0]
        self.assertEqual(plan_fixes([LEGACY],[source],[]),({},[]))
        self.assertNotIn('if count <> 0 then for',translate(source)[0])

    def test_changed_unknown_missing_or_duplicate_fix_fails(self):
        for requested in [['unknown'],['crc32-bounds'],['crc32-bounds','crc32-bounds']]:
            with self.subTest(requested=requested), self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([],[],requested)
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/'uCRC32.mpas'
            changed.write_bytes(LEGACY.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([changed],[read_source(changed)[0]],['crc32-bounds'])
