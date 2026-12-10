import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


FUNCTION = ("function Receive(Incoming:char):byte; begin "
            "if Incoming='$' then begin Incoming:=#0; end; "
            'Stored[0]:=Incoming; result:=Byte(Incoming); end; ')


class CharValueParameterTests(unittest.TestCase):
    def test_scoped_body_and_three_local_argument_forms(self):
        code,_ = translate('program Probe; var Stored:string[4]; Original:char; N:byte; '+FUNCTION+
                           "begin Original:='A'; N:=Receive(Original); Receive(Stored[N]); Receive(#13); end.")
        self.assertIn('Incoming=System.AnsiChar(36)',code)
        self.assertIn('Incoming:=System.AnsiChar(0)',code)
        self.assertIn('Stored[0]:=System.Byte(Incoming)',code)
        self.assertIn('N:=Receive(Original)',code)
        self.assertIn('Receive(System.AnsiChar(Stored[N]))',code)
        self.assertIn('Receive(System.AnsiChar(13))',code)

    def test_boolean_char_predicate_accepts_a_verified_record_string_element(self):
        source = ("program Probe; type TPayload=record Text:string[8];end; "
                  "var Payload:TPayload; I:Byte; Found:Boolean; "
                  "function IsDigit(Value:Char):Boolean; "
                  "begin Result := (Value >= '0') and (Value <= '9'); end; "
                  "begin Found:=IsDigit(Payload.Text[1+I]); end.")
        code = translate(source)[0]
        self.assertIn('Value >= System.AnsiChar(48)',code)
        self.assertIn('Value <= System.AnsiChar(57)',code)
        self.assertIn('IsDigit(System.AnsiChar(Payload.Text[1+I]))',code)

    def test_numeric_char_function_in_arithmetic_accepts_a_verified_record_element(self):
        source = ("program Probe; type TPayload=record Text:string[8];end; "
                  "var Payload:TPayload; Value:Word; "
                  "function Decode(Incoming:Char):Byte; "
                  "begin Result := Byte(Incoming); end; "
                  "begin Value:=2000+Decode(Payload.Text[0])*10+Decode(Payload.Text[1]); end.")
        code = translate(source)[0]
        self.assertIn('Decode(System.AnsiChar(Payload.Text[0]))*10', code)
        self.assertIn('+Decode(System.AnsiChar(Payload.Text[1]))', code)

    def test_assigns_char_parameter_to_checked_byte_storage(self):
        source = ("program P; var Last:Byte; function Receive(Input:Char):Byte; "
                  "var Local:Byte; begin Local:=Input; Last:=Input; Result:=Local; end; "
                  "begin Last:=Receive(#255); end.")
        code, _ = translate(source)
        self.assertIn('Local:=System.Byte(Input)', code)
        self.assertIn('Last:=System.Byte(Input)', code)
        for old, replacement in (('Local:Byte', 'Local:Word'), ('Local:=Input', 'Local:=Input+1'),
                                 ('var Last:Byte', 'type Byte=Word; var Last:Byte')):
            with self.subTest(replacement=replacement),self.assertRaisesRegex(CompatibilityError,'MP001|MP017'):
                translate(source.replace(old,replacement))

    def test_checks_a_two_byte_char_write_against_buffer_extent(self):
        source = ("program P; var Text:string[5]; "
                  "procedure Digits(var Destination:Char; Value:Byte); var P:^Char; "
                  "begin P:=@Destination; P^:='0'+Value div 10; Inc(P); "
                  "P^:='0'+Value mod 10; end; "
                  "begin Digits(Text[4],12); end.")
        code, _ = translate(source)
        self.assertIn('Digits(System.PAnsiChar(@Text[4])^,12)', code)
        self.assertIn('System.AnsiChar(System.Byte(48+Value div 10))', code)
        self.assertIn('System.AnsiChar(System.Byte(48+Value mod 10))', code)
        for target in ('Text[5]', 'Text[6]', 'Text I', 'Text[Index]', 'Text'):
            with self.subTest(target=target),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace('Text[4]',target))

    def test_uses_public_imported_char_storage_in_direct_statements(self):
        owner = 'unit Flags; var Side:Char; implementation var Hidden:Char; end.'
        caller = ("program P; uses Flags; begin if Ready then Side:='E' else Side:=#0; "
                  "if Side='E' then Ready:=False; end.")
        paths = ['Flags.mpas','P.mpas']
        project = StringProject([owner,caller],paths)
        code, _ = translate(caller,paths[1],project_string_storage=project)
        self.assertIn('Side:=System.AnsiChar(69)', code)
        self.assertIn('Side:=System.AnsiChar(0)', code)
        self.assertIn('Side=System.AnsiChar(69)', code)
        for replacement in ('Hidden', 'Flags.Side'):
            source = caller.replace('Side',replacement)
            project = StringProject([owner,source],paths)
            with self.subTest(replacement=replacement),self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(source,paths[1],project_string_storage=project)
        shadow = caller.replace('uses Flags;', 'uses Flags; var Side:Word;')
        project = StringProject([owner,shadow],paths)
        with self.assertRaisesRegex(CompatibilityError,'MP001'):
            translate(shadow,paths[1],project_string_storage=project)

    def test_interface_prototype_and_unrelated_lexical_name(self):
        code,_ = translate('unit Probe; function Receive(InterfaceName:char):byte; implementation '
                           'var Stored:string[4]; '+FUNCTION+
                           'procedure Separate; var Incoming:byte; begin Incoming:=1; end; end.')
        self.assertIn('function Receive(Incoming:char):byte;',code)
        self.assertIn('begin Incoming:=1; end;',code)

    def test_unverified_modes_and_imported_calls_remain_guarded(self):
        for signature in ('var Incoming:char','const Incoming:char'):
            source = ('program Probe; var Stored:string[4]; '+FUNCTION.replace('Incoming:char',signature)+
                      'begin end.')
            with self.subTest(signature=signature), self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(source)
        byte_body = FUNCTION.replace('Incoming:char','Incoming:byte')
        byte_code = translate('program Probe; var Stored:string[4]; '+byte_body+'begin end.')[0]
        self.assertIn('Incoming=System.Byte(36)',byte_code)
        self.assertIn('Incoming:=System.Byte(0)',byte_code)

        owner = 'unit Recv; function Receive(Incoming:char):byte; implementation end.'
        caller = 'program Probe; uses Recv; begin Receive(#13); end.'
        project = StringProject([owner,caller],['Recv.mpas','Probe.mpas'])
        with self.assertRaisesRegex(CompatibilityError,'MP001'):
            translate(caller,'Probe.mpas',project_string_storage=project)


if __name__ == '__main__':
    unittest.main()
