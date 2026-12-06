from pathlib import Path
import tempfile
import unittest
from compat.frontend import CompatibilityError
from compat.includes import IncludeResolver
from compat.preprocessor import preprocess,source_location


class IncludeTests(unittest.TestCase):
    def test_nested_flags_source_map_and_eof_comment(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve();main=root/'Main.mpas';outer=root/'outer.inc';inner=root/'inner.inc'
            inner.write_bytes(b'const InnerValue = 7; // EOF comment')
            outer.write_bytes(b'{$define ChildFlag}\r\n{$I inner.inc}\r\nconst OuterValue = 8;\r\n')
            source='program P;\r\n{$include outer.inc}\r\n{$ifdef ChildFlag}var X:dword;{$endif}\r\nbegin X:=InnerValue;end.'
            result,info=preprocess(source,str(main),include_loader=IncludeResolver([root]))
            self.assertIn('var X:dword;',result)
            self.assertIn('childflag',info['finalLocalFlags'])
            for name,path,line in [('InnerValue',inner,1),('OuterValue',outer,3),('begin',main,4)]:
                position=result.index(name);prefix=result[:position]
                actual=source_location(info,prefix.count('\n')+1,len(prefix.rsplit('\n',1)[-1])+1)
                self.assertEqual(actual[0:2],(str(path),line))
            self.assertEqual(len(info['includes']),2)

    def test_search_order_boundaries_missing_cycles_and_statement_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);a=root/'a';b=root/'b';a.mkdir();b.mkdir()
            (a/'v.inc').write_bytes(b'const A=1;');(b/'v.inc').write_bytes(b'const B=2;')
            resolver=IncludeResolver([a],[b])
            text,_=preprocess('{$I v.inc}',str(a/'main.mpas'),include_loader=resolver)
            self.assertIn('A=1',text)
            for content in ['{$I ../outside.inc}','{$I C:/outside.inc}','{$I missing.inc}']:
                with self.subTest(content=content),self.assertRaisesRegex(CompatibilityError,'PP005'):
                    preprocess(content,str(a/'main.mpas'),include_loader=resolver)
            for content in ['{$I v.inc}','begin X:=1;end;','const A = 1','{$ifdef X}const A=1;']:
                (a/'v.inc').write_text(content)
                with self.subTest(content=content),self.assertRaises(CompatibilityError):
                    preprocess('{$I v.inc}',str(a/'main.mpas'),include_loader=resolver)

    def test_excluded_include_does_not_read_and_partial_blocks_rejected(self):
        def forbidden(*args):raise AssertionError('Inactive file opened')
        preprocess('{$ifdef X}{$I secret.inc}{$endif}',include_loader=forbidden)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'v.inc').write_bytes(b'{$else}const V=1;')
            with self.assertRaisesRegex(CompatibilityError,'ELSE without'):
                preprocess('{$ifdef X}{$else}{$I v.inc}{$endif}',str(root/'main.mpas'),include_loader=IncludeResolver([root]))


if __name__=='__main__':unittest.main()
