import unittest
from compat.frontend import translate,tokenize,CompatibilityError,original_location
from compat.records import parameter_regions


class OperatorTests(unittest.TestCase):
    def test_numeric_operator_header_body_and_map_survive(self):
        source=('unit V; interface type T=record x:real;end; '
                'operator + (const a,b:T) value:T; implementation '
                'operator + (const a,b:T) value:T;begin value.x:=a.x+b.x;end;end.')
        generated,mapping=translate(source)
        self.assertIn('operator + (const a,b:T) value:T;',generated)
        self.assertIn('value.x:=a.x+b.x',generated)
        pos=generated.index('value.x:=')
        self.assertEqual(original_location(mapping,1,pos+1),(1,source.index('value.x:=')+1))

    def test_operator_parameters_have_real_parameter_regions(self):
        source='operator * (const p:T; scale:real) value:T;'
        tokens=[t for t in tokenize(source) if t.kind not in ('comment','space')]
        regions=parameter_regions(tokens)
        self.assertEqual(len(regions),2)
        self.assertEqual([tokens[a].text for a,b,var in regions],['const','scale'])
        self.assertFalse(any(var for a,b,var in regions))

    def test_legacy_string_and_anonymous_array_parameters_stay_guarded(self):
        cases=[
            'program P;type T=string[8];operator +(const a,b:T) value:T;begin end;begin end.',
            'program P;type T=record text:string[8];end;operator +(const a,b:T) value:T;begin end;begin end.',
            'program P;type T=record n:word;end;operator *(const a:T; b:array[4]of word) value:T;begin end;begin end.',
        ]
        for source in cases:
            with self.subTest(source=source),self.assertRaises(CompatibilityError):translate(source)


if __name__=='__main__':unittest.main()
