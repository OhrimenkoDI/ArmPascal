import unittest
from compat.frontend import CompatibilityError, original_location, translate
from compat.preprocessor import flags_from_pld, map_source_edits, preprocess, replace_mapped_text


class PreprocessorTests(unittest.TestCase):
    def test_nested_exclusion_local_flags_and_coordinates(self):
        source=('program P;\r\n{$define Outer}\r\n{$ifdef Missing}\r\n'
                '{$define Ghost}{$ifndef Outer}invalid;{$else}sbit;{$endif}\r\n'
                '{$else}{$ifdef OUTER}Keep:=1;{$endif}{$endif}\r\n'
                '{$ifdef Ghost}Bad:=2;{$endif}\r\nend.')
        text,info=preprocess(source,'P.mpas')
        self.assertIn('Keep:=1;',text);self.assertNotIn('sbit',text);self.assertNotIn('Bad',text)
        self.assertEqual(len(text),len(source))
        self.assertEqual([i for i,c in enumerate(text) if c in '\r\n'],[i for i,c in enumerate(source) if c in '\r\n'])
        self.assertEqual(info['finalLocalFlags'],['outer'])
        code,mapping=translate(text,'P.mpas')
        line=next(i+1 for i,l in enumerate(code.splitlines()) if 'Keep' in l)
        col=code.splitlines()[line-1].index('Keep')+1
        self.assertEqual(original_location(mapping,line,col),(5,source.splitlines()[4].index('Keep')+1))

    def test_original_edits_follow_mapped_rewrites(self):
        path='P.mpas'
        source='program P; begin Before; Target end.'
        _,info=preprocess(source,path)
        old_position=source.index('Target')
        edit=(old_position,old_position+6,'NewTarget')
        insert_at=source.index('Before')
        text,mapping=replace_mapped_text(info,[(insert_at,insert_at+6,'LongerBefore')])
        [(start,end,replacement)]=map_source_edits(mapping,path,[edit])
        self.assertEqual((text[start:end],replacement),('Target','NewTarget'))
        with self.assertRaisesRegex(ValueError,'overlaps an earlier rewrite'):
            map_source_edits(mapping,path,[(insert_at-1,old_position+6,'Conflict')])

    def test_comments_literals_and_inactive_includes(self):
        source="program P; // {$define BAD}\n{$ifdef OFF}{$include missing.inc}{$endif}\nS:='{$define NO}';"
        text,info=preprocess(source)
        self.assertIn("'{$define NO}'",text)
        self.assertEqual(info['finalLocalFlags'],[])
        self.assertNotIn('missing.inc',text)

    def test_invalid_or_unverified_directives_fail_explicitly(self):
        for source in ['{$else}','{$endif}','{$ifdef X}','{$ifdef X}{$else}{$else}{$endif}',
                       '{$ifdef X Y}{$endif}','{$define X=1}','{$include a.inc}',
                       '{$mode objfpc}','(*$ifdef X*)','{$ifdef __UNKNOWN__}{$endif}',
                       '{$ifdef STM32H743VI}{$endif}']:
            with self.subTest(source=source),self.assertRaises(CompatibilityError):preprocess(source)
        text,_=preprocess('{$ifdef STM32H743VI}YES{$endif}',defines=['STM32H743VI'])
        self.assertIn('YES',text)
        text,_=preprocess('{$define __CUSTOM__}{$undef __CUSTOM__}{$ifndef __CUSTOM__}YES{$endif}')
        self.assertIn('YES',text)

    def test_pld_flags_and_per_source_scope(self):
        flags=flags_from_pld(' // comment\r\n Foo \r\nBAR\nfoo\n')
        self.assertEqual(flags,{'foo','bar'})
        _,a=preprocess('{$undef Foo}{$define LOCAL}',defines=flags)
        text,b=preprocess('{$ifdef FOO}YES{$endif}{$ifdef LOCAL}NO{$endif}',defines=flags)
        self.assertIn('YES',text);self.assertNotIn('NO',text)
        self.assertEqual(b['finalLocalFlags'],['bar','foo'])
        self.assertEqual(flags,{'foo','bar'})
        for value in ['A=1','A B','{$define A}','1BAD','A // trailing comment']:
            with self.subTest(value=value),self.assertRaises(CompatibilityError):flags_from_pld(value)


if __name__=='__main__':unittest.main()
