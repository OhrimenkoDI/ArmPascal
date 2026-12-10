import unittest
from compat.frontend import translate,CompatibilityError,original_location
from compat.strings import project_symbols
from compat.string_project import StringProject

STORE="unit Store;const Cap=12;Banner:string[4]='OK';var Shared:string[Cap];Buffer:array[2..6]of char;implementation var Hidden:string[3];end."


def convert(source,*units):
    sources=[source,*units];paths=['main',*[f'unit{i}' for i in range(len(units))]]
    routines,strings,aliases,records,chars=project_symbols(sources,paths,with_char_types=True)
    storage=StringProject(sources,paths)
    return translate(source,paths[0],project_string_storage=storage,project_routines=routines,
        project_strings=strings,project_string_types=aliases,project_records=records,project_char_types=chars)


class StringImportTests(unittest.TestCase):
    def test_direct_import_operations_and_maps(self):
        source="program P;uses Store;begin Shared:='AB';Shared:=Shared+'C';N:=Length(Shared);N:=SizeOf(Buffer);Buffer[2]:=65;N:=byte(Buffer[2]);P:=@Shared;Missing:=0;end."
        code,mapping=convert(source,STORE)
        self.assertIn('MikroStringLength(Shared)',code)
        self.assertIn('MikroStringAssignLiteral(Shared',code)
        self.assertIn('__APCConcat(Shared',code)
        self.assertEqual(original_location(mapping,1,code.index('Missing')+1),(1,source.index('Missing')+1))

    def test_named_exported_string_uses_its_declaring_units_capacity(self):
        owner = ("unit Store; const Cap=8; type TBase=string[Cap]; TShared=TBase; "
                 "var Shared:TShared; implementation end.")
        src = ("program P; uses Store; var Local:string[8]; "
               "begin Shared:='ABCDE'; Local:=Shared; N:=Length(Shared); end.")
        code,_ = convert(src,owner,'unit Unrelated; type TBase=string[2]; implementation end.')
        self.assertIn("MikroStringAssignLiteral(Shared,'ABCDE')",code)
        self.assertIn('MikroStringCopy(Local,Shared)',code)
        self.assertIn('MikroStringLength(Shared)',code)
        with self.assertRaisesRegex(CompatibilityError, 'capacity'):
            convert(src.replace('ABCDE','123456789'),owner)
        with self.assertRaisesRegex(CompatibilityError, 'MP016'):
            convert(src.replace("Shared:='ABCDE'", "Store.Shared:='ABCDE'"),owner)


    def test_imported_readonly_constant(self):
        code,_=convert('program P;uses Store;begin Shared:=Banner;N:=Length(Banner);P:=@Banner;end.',STORE)
        self.assertIn('MikroStringCopy(Shared,Banner)',code)
        for action in ["Banner:='X'",'Banner[0]:=65','Inc(Banner[0])','WordToStr(1,Banner)']:
            with self.subTest(action=action),self.assertRaises(CompatibilityError):
                convert('program P;uses Store;begin '+action+';end.',STORE)

    def test_private_transitive_conflicting_and_qualified_rejected(self):
        other='unit Other;var Shared:word;implementation end.'
        cases=[
            ('program P;begin N:=Length(Shared);end.',[STORE]),
            ('program P;uses Store;begin Hidden:=Shared;end.',[STORE]),
            ('program P;uses Via;begin Shared:=Banner;end.',[STORE,'unit Via;uses Store;implementation end.']),
            ('program P;uses Store,Other;begin Shared:=Banner;end.',[STORE,other]),
            ('program P;uses Store,Other;begin Shared:=Banner;end.',[STORE,STORE.replace('unit Store','unit Other')]),
            ('program P;uses Store;var Shared:string[12];begin end.',[STORE]),
            ('program P;uses Store;procedure F(Shared:word);begin end;begin end.',[STORE]),
            ('program P;uses Store;begin Store.Shared:=Banner;end.',[STORE]),
            ('program P;uses Store;begin with R do Shared:=Banner;end.',[STORE]),
            ('program P;uses Store;begin N:=Length(Shared);end.',[STORE,STORE]),
            ('program P;uses AliasStore;begin N:=Length(Shared);end.', ['unit AliasStore;type S=string[8];implementation var Shared:S;end.']),
            ('program P;uses AliasStore;begin N:=Length(Shared);end.', ['unit AliasStore;type S=string[8];var Shared:S;absolute $20000000;implementation end.']),
        ]
        for source,units in cases:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP016'):convert(source,*units)

    def test_implementation_import_visibility_and_unrelated_names(self):
        consumer="unit Worker;procedure Run;implementation uses Store;procedure Run;begin Shared:='AB';end;end."
        code,_=convert(consumer,STORE)
        self.assertIn('MikroStringAssignLiteral(Shared',code)
        with self.assertRaisesRegex(CompatibilityError,'not visible'):
            convert('unit Worker;const N=SizeOf(Shared);implementation uses Store;end.',STORE)
        # A same-named variable in an unrelated unit cannot override the direct import.
        other='unit Other;var Shared:string[2];implementation end.'
        source="program P;uses Store;begin Shared:='FOUR';end."
        self.assertEqual(convert(source,STORE,other)[0],convert(source,other,STORE)[0])
        # Formal parameter names of another unit are not exported globals.
        code,_=convert(source.replace('uses Store','uses Store,Helper'),STORE,
            'unit Helper;procedure Run(Shared:word);implementation procedure Run(Shared:word);begin end;end.')
        self.assertIn('MikroStringAssignLiteral(Shared',code)

    def test_consumer_cannot_invent_capacity(self):
        with self.assertRaisesRegex(CompatibilityError,'capacity'):
            convert("program P;uses Store;begin Shared:='0123456789012';end.",STORE)
        with self.assertRaisesRegex(CompatibilityError,'capacity'):
            convert("program P;uses Bad;begin Shared:='A';end.",'unit Bad;var Shared:string[Missing];implementation end.')

    def test_imported_storage_outside_nested_with(self):
        source = ("program P;uses Store;type T=record Current:word;end;var R,S:T;N:word;"
                  "begin Shared:='ABC';with R do begin with S do begin Current:=2;end;"
                  "case Current of 0:begin Current:=1;end;end;end;"
                  "N:=Length(Shared);Buffer[2]:=65;end.")
        code,_ = convert(source,STORE)
        self.assertIn('MikroStringAssignLiteral(Shared',code)
        self.assertIn('MikroStringLength(Shared)',code)
        self.assertIn('with R do begin with S do begin Current:=2;end;',code)

    def test_imported_storage_in_a_with_is_ambiguous(self):
        declarations = "program P;uses Store;type T=record Current:word;end;var R:T;Ptr:^T;"
        for statement, reason in (
            ('with R do begin N:=Shared;end','may be shadowed'),
            ('with R do begin N:=Length(Banner);end','may be shadowed'),
            ('with Shared do begin N:=0;end','may be shadowed'),
            ('with R do N:=0','requires a structured WITH'),
            ('with Ptr^ do begin Shared:=0;end','MP021|requires a structured WITH'),
            ('with R,R do begin N:=0;end','requires a structured WITH'),
        ):
            source = declarations + "begin Shared:='AB';" + statement + ';end.'
            with self.subTest(statement=statement), self.assertRaisesRegex(CompatibilityError,reason):
                convert(source,STORE)
        shadow = (declarations.replace('Current:word','Shared:word')
                  + "begin Shared:='AB';with R do begin Shared:=0;end;end.")
        with self.assertRaisesRegex(CompatibilityError,'MP016.*shadowed'):
            convert(shadow,STORE)


if __name__=='__main__':unittest.main()
