import unittest
from compat.frontend import translate,CompatibilityError
from compat.string_project import StringProject

class ConstPointerTests(unittest.TestCase):
    def test_project_scope_accepts_descriptor_pointer_table(self):
        from compat.project_scope import plan_imports
        program = 'program P; begin end.'
        unit = 'unit Descriptors; var Table: array[4] of ^const char; implementation end.'
        _, _, units = plan_imports([program, unit], ['P.mpas', 'Descriptors.mpas'])
        self.assertEqual(units, ['Descriptors'])

    def test_record_field_may_match_unrelated_string_parameter(self):
        source = 'unit U; type T = record Value: word; end; var Setup: T; implementation procedure Check; begin Setup.Value := 1; end; end.'
        other = 'unit CLI; implementation procedure Convert(var Value: string[40]); begin end; end.'
        storage = StringProject([source, other], ['U.mpas', 'CLI.mpas'])
        code, _ = translate(source, 'U.mpas', project_strings={'value'}, project_string_storage=storage)
        self.assertIn('Setup.Value := 1', code)

    def test_scalars_tables_cast_read_increment(self):
        code,_=translate('program P;const Cap=2;var Ptr,Other:^const char;Table:array[Cap]of ^const char;begin Ptr:=^const char(@Table);Other:=Ptr;Inc(Ptr);Dec(Other);Table[0]:=Ptr;Other:=Table[0];Other^:=Other^;end.')
        self.assertIn('APCConstPointers.TAPCConstCharPointer',code)
        self.assertIn('array[0..1]',code)
        self.assertIn('APCConstPointers.APCMakeConstCharPointer',code)
        self.assertIn('APCConstPointers.APCIncConstCharPointer(Ptr)',code)
        self.assertIn('Other.ReadValue():=Other.ReadValue()',code) # backend rejects the LHS
        self.assertEqual(code.count('TAPCConstCharPointer'),2)

    def test_imports_and_array_read(self):
        unit='unit U;var Table:array[3..5]of ^const char;implementation end.'
        source='program P;uses U;var Value:dword;begin Value:=byte(Table[3]^);Value:=dword(Table[4]);Inc(Table[5]);end.'
        project=StringProject([source,unit],['P.mpas','U.mpas'])
        code,_=translate(source,project_string_storage=project)
        self.assertIn('Table[3].ReadValue()',code)
        self.assertIn('APCConstPointers.APCConstCharAddress(Table[4])',code)
        self.assertIn('APCConstPointers.APCIncConstCharPointer(Table[5])',code)

    def test_reject_unsupported_declarations_and_scopes(self):
        for source in [
            'program P;var Ptr:^const byte;begin end.',
            'program P;type T=^const char;begin end.',
            'program P;type T=record Ptr:^const char;end;begin end.',
            'program P;procedure F(Ptr:^const char);begin end;begin end.',
            'program P;procedure F;var Ptr:^const char;begin end;begin end.',
            'program P;const Ptr:^const char;begin end.',
            'program P;const Ptr:^byte;begin end.',
            'program P;const Ptr:^byte=nil;begin end.',
            'program P;var Table:array[0]of ^const char;begin end.',
            'program P;var Table:array[5..3]of ^const char;begin end.',
            'program P;var Table:array[2]of array[2]of ^const char;begin end.',
            'program P;var Ptr:^const char;procedure F(Ptr:word);begin end;begin end.',
            'program P;var Ptr:^const char;begin with Ptr^ do begin end;end.',
            'program P;uses Missing;var Ptr:^const char;begin end.',
            'program P;type Char=byte;var Ptr:^const char;begin end.',
            'program P;var Ptr:^const char;procedure Inc;begin end;begin Inc(Ptr);end.',
            'program P;type E=(Ptr,Another);var Ptr:^const char;begin end.',
        ]:
            with self.subTest(source=source),self.assertRaises(CompatibilityError) as err:translate(source)
            self.assertIn(err.exception.code,('MP026','MP018'))

    def test_readonly_address_and_internal_members_are_rejected(self):
        for expression in ('@Ptr^','@(Ptr^)','@((Ptr^))','Ptr.FAddress','Ptr.ReadValue','Table[0].FAddress','U.Ptr^'):
            source='program P;var Ptr:^const char;Table:array[1]of ^const char;X:dword;begin X:=dword('+expression+');end.'
            with self.subTest(expression=expression),self.assertRaises(CompatibilityError):translate(source)

    def test_import_conflicts_visibility_and_non_transitive_exports(self):
        unit='unit U;var Ptr:^const char;implementation end.'
        another='unit V;var Ptr:word;implementation end.'
        for source in [
            'program P;uses U,V;begin Inc(Ptr);end.',
            'program P;uses U;var Ptr:word;begin Inc(Ptr);end.',
            'unit P;const X=dword(Ptr);implementation uses U;end.',
        ]:
            project=StringProject([source,unit,another],['P.mpas','U.mpas','V.mpas'])
            with self.subTest(source=source),self.assertRaises(CompatibilityError):translate(source,project_string_storage=project)
        # A private name from an unrelated unit must never activate rewriting.
        other='unit V;uses U;implementation end.'
        source='program P;uses V;var Ptr:^byte;begin Inc(Ptr);end.'
        project=StringProject([source,unit,other],['P.mpas','U.mpas','V.mpas'])
        code,_=translate(source,project_string_storage=project)
        self.assertNotIn('APCConstPointers',code)

    def test_imported_enum_conflicts_and_unverified_opaque_calls(self):
        unit='unit U;var Ptr:^const char;implementation end.'
        other='unit V;type E=(Ptr,Other);implementation end.'
        source='program P;uses U,V;begin Inc(Ptr);end.'
        project=StringProject([source,unit,other],['P.mpas','U.mpas','V.mpas'])
        with self.assertRaises(CompatibilityError):translate(source,project_string_storage=project)
        for expression in ('System.PByte(Ptr)','System.PByte((Ptr))','Unknown(Ptr)'):
            source='program P;var Ptr:^const char;Other:^byte;begin Other:='+expression+';end.'
            with self.subTest(expression=expression),self.assertRaises(CompatibilityError):translate(source)
        code,_=translate('program P;var Ptr:^const char;X:dword;begin X:=dword((Ptr));end.')
        self.assertIn('APCConstPointers.APCConstCharAddress((Ptr))',code)

    def test_comments_maps_and_unrelated_code(self):
        source='program P;var Ptr:^ {keep} const char;begin Inc(Ptr);end.'
        code,mapping=translate(source)
        self.assertIn('{keep}',code);self.assertEqual(mapping['original'],source)
        ordinary='program P;var Ptr:^byte;begin Inc(Ptr);end.'
        self.assertNotIn('APCConstPointers',translate(ordinary)[0])

if __name__=='__main__':unittest.main()
