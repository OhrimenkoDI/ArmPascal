import unittest
from compat.frontend import translate,CompatibilityError,original_location


class MemoryCopyTests(unittest.TestCase):
    def test_direct_call_and_source_map(self):
        source='program P;var src,dst:dword;begin memcpy(@dst,@src,4);Missing:=0;end.'
        result,mapping=translate(source)
        self.assertIn('MikroMemcpy(@dst,@src,4)',result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,source.index('Missing')+1))

    def test_reserved_routine_and_qualified_calls_fail(self):
        for source in ['program P;procedure memcpy;begin end;begin end.',
                       'program P;begin U.memcpy(a,b,1);end.',
                       'program P;begin p:=@memcpy;end.']:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP013'):translate(source)


if __name__=='__main__':unittest.main()
