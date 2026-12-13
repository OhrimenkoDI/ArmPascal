"""Direct scalar copy calls with independent same-named declarations."""
import unittest
from itertools import product

from compat.frontend import translate, CompatibilityError
from test_with_peer_calls import SOURCE as UNIQUE, TEXT


SOURCE = UNIQUE.replace('Value', 'a')
LOCAL = UNIQUE.replace('Value', 'Keep').replace('var Item:T;', 'var Keep:Byte; Item:T;')
KINDS = ('Byte', 'Word', 'DWord')


class CalledNamesTests(unittest.TestCase):
    def reject(self, src, string=False):
        if string:
            src = src.replace('var Seen:', TEXT+'var Seen:')
        with self.assertRaises(CompatibilityError) as caught:
            translate(src, 'CalledNames.mpas')
        d = caught.exception
        line = src.count('\n',0,src.index('with Ptr^'))+1
        self.assertEqual((d.code,d.line,d.column),
                         ('MP016',line,3) if string else ('MP021',line,11))

    def test_scopes_and_phases(self):
        for base in (SOURCE, LOCAL):
            for src in (base,base.replace('  Save(B);\n',''),base.replace('  Save(A);\n','')):
                for typed in (src,src.replace('PT=^T;', '').replace('Ptr:PT;', 'Ptr:^T;')):
                    for extra in ('',TEXT):
                        generated,_ = translate(typed.replace('var Seen:',extra+'var Seen:'))
                        self.assertIn('with Ptr^ do begin',generated)
                        self.assertEqual(generated.count('Save('),src.count('Save('))

    def test_compare_to_actual_not_identically_named_binding(self):
        for shadow,actual,formal,dest in product(KINDS,repeat=4):
            src = SOURCE.replace('  Save(A);\n','').replace('A,B:Word',f'A:{shadow};B:{actual}')
            src = src.replace('a:Word',f'a:{formal}').replace('Seen:Word',f'Seen:{dest}')
            with self.subTest(types=(shadow,actual,formal,dest)):
                if actual==formal==dest:
                    self.assertIn('Save(B);', translate(src)[0])
                else:
                    self.reject(src)

    def test_require_procedure_call_end(self):
        for base in (SOURCE,UNIQUE):
            for bad in ('Save(1)(2);', 'Save(1)+2;', 'Store(1,2)(3);'):
                self.reject(base.replace('Store(1,2);',bad))
            good='if Seen=1 then Save(1) else Store((1+2),3)'
            self.assertIn(good, translate(base.replace('Store(1,2);',good))[0])

    def test_grouped_calls_and_multiple_owners(self):
        src = SOURCE.replace('Seen:Word;', 'Seen:Word; Next:Word;')
        src = src.replace('Save(a:', 'Save(b,a:').replace('Seen:=a;', 'Seen:=a; Next:=b;')
        src = src.replace('Save(B);','Save(B,A);').replace('Save(A);','Save(A,B);')
        src = src.replace('procedure Store', 'procedure Aux(A:Byte); begin Seen:=A; end;\nprocedure Store')
        src = src.replace('Store(1,2);','Aux(4); Store(1,2);')
        self.assertIn('Save(B,A);',translate(src)[0])
        for old,new in (('Aux(4);','Aux();'), ('Aux(4);','Aux(4,5);'),
                        ('Store(1,2);','Store(1);'),('Aux(4);','Aux(A);'),
                        ('Save(B,A);','Save(B);'),('Save(A,B);','Save(A,B); Save(B);'),
                        ('Save(b,a:', 'Save(a,A:'),('Next:=b;', 'Next:=a;')):
            self.reject(src.replace(old,new))

    def test_no_aliases_calls_or_shared_storage(self):
        for src in (SOURCE,LOCAL):
            for old,new in (('Save(B);', 'Save(Ptr);'), ('Save(A);', 'Save(Item.Orig);'),
                            ('Save(B);', 'Save(@B);'), ('Save(B);', 'Save(B+1);'),
                            ('Save(A);', 'Store(A,B);'), ('Save(A);', 'Save(A); Save();'),
                            ('Mirror:=Orig;', 'Save(B);'), ('Mirror:=Orig;', 'Ptr:=nil;'),
                            ('Ptr:=@Item;', 'Ptr:=@Item; Save(B);'),
                            ('Store(1,2);', 'Save(); Store(1,2);'),
                            ('Store(1,2);', 'Store(1,2); Save(1,2);'),
                            ('procedure Save(', 'procedure Save(var ')):
                for string in (False,True):
                    with self.subTest(old=old,new=new,string=string):
                        self.reject(src.replace(old,new),string)
        for decl in ('var A:Word;', 'type TExtra=record A:Word; end;', 'const A=1;'):
            self.reject(SOURCE.replace('var Seen:',decl+' var Seen:'))
        self.reject(LOCAL.replace('Save(A);','Save(Keep);'))
        self.reject(LOCAL.replace('Keep:Byte;', 'Keep:Byte; kEEP:Word;'))


if __name__ == '__main__':
    unittest.main()
