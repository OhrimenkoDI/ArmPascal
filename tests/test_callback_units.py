import unittest
from compat.frontend import translate, CompatibilityError
from compat.callback_project import CallbackProject

TYPES='unit Types;interface type T=function(p:^byte):byte;R=record Slot:^T;end;implementation end.'
STORE='unit Store;interface uses Types;var Shared:^T;Table:R;implementation end.'


def convert(source, *units):
    sources=[source,*units]
    paths=['main',*[f'unit{i}' for i in range(len(units))]]
    project=CallbackProject(sources,paths)
    return [translate(s,p,project_callbacks=project)[0] for s,p in zip(sources,paths)]


class CallbackUnitTests(unittest.TestCase):
    def test_import_type_variable_and_field(self):
        text=convert('program P;uses Types,Store;var C:^T;begin C:=Shared;C^(nil);Table.Slot^(nil);end.',TYPES,STORE)
        self.assertIn('C:T',text[0]);self.assertIn('C(nil)',text[0])
        self.assertIn('Table.Slot(nil)',text[0]);self.assertIn('Shared:T',text[2])
        # Formal parameter names are not exported globals and must not shadow
        # a callback variable declared by a different module.
        text=convert('program P;uses Types,Other;var p:^T;begin p^(nil);end.',TYPES,
                     'unit Other;procedure F(p:byte);implementation procedure F(p:byte);begin end;end.')
        self.assertIn('p(nil)',text[0])

    def test_implementation_import_and_private_type(self):
        private='unit PrivateUnit;interface implementation type Hidden=function(p:^byte):byte;var Secret:^Hidden;end.'
        consumer='unit Worker;interface function Run:byte;implementation uses Types;var C:^T;function Run:byte;begin result:=C^(nil);end;end.'
        text=convert('program P;uses Worker;begin end.',consumer,TYPES,private)
        self.assertIn('result:=C(nil)',text[1]);self.assertIn('Secret:Hidden',text[3])

    def test_unrelated_units_do_not_export_names_globally(self):
        unrelated='unit Other;interface type R=record Slot:^byte;end;implementation end.'
        text=convert('program P;uses Types;var C:^T;begin C^(nil);end.',TYPES,unrelated)
        self.assertIn('C(nil)',text[0])

    def test_reject_visibility_and_ambiguity(self):
        private=TYPES.replace('interface type','interface implementation type').replace('implementation end.','end.')
        cases=[
            ('program P;var C:^T;begin end.',[TYPES]),
            ('program P;uses Types;var C:^T;begin end.',[private]),
            ('program P;uses Store;var C:^T;begin end.',[TYPES,STORE]),
            ('unit P;interface var C:^T;implementation uses Types;end.',[TYPES]),
            ('program P;uses Types,Other;var C:^T;begin end.',[TYPES,TYPES.replace('unit Types','unit Other')]),
            ('program P;uses Types;type T=function(p:^byte):byte;begin end.',[TYPES]),
            ('program P;uses Types;var C:^Types.T;begin end.',[TYPES]),
            ('program P;uses Types,Store;begin Store.Shared^(nil);end.',[TYPES,STORE]),
            ('program P;uses Types,Store;var Shared:^byte;begin Shared^(nil);end.',[TYPES,STORE]),
            ('program P;uses Types,Store,Other;begin Shared^(nil);end.',[TYPES,STORE,'unit Other;interface var Shared:^byte;implementation end.']),
            ('program P;uses Types,Other;var Table:R;begin Table.Slot^(nil);end.',[TYPES,'unit Other;interface type Z=record Slot:^byte;end;implementation end.']),
            ('program P;uses Types;var C:^T;procedure X;external;begin end.',[TYPES]),
            ('program P;uses Types;var C:array[2]of ^T;begin end.',[TYPES]),
            ('program P;uses Types;procedure F(C:^T);begin end;begin end.',[TYPES]),
            ('program P;uses Types,Other;var C:^T;begin end.',[TYPES,'unit Other;type T=byte;implementation end.']),
            ('program P;uses Types,Other;var C:^T;begin end.',[TYPES,'unit Other;var C:^byte;implementation end.']),
            ('program P;uses Other;type T=function(p:^byte):byte;begin end.', ['unit Other;type T=byte;implementation end.']),
            ('program P;uses Other;type T=function(p:^byte):byte;begin end.', ['unit Other;type byte=word;implementation end.']),
        ]
        for source,units in cases:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP018'):
                convert(source,*units)


if __name__=='__main__':unittest.main()
