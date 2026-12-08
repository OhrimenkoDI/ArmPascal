import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


HEADER = 'function Match(Count:byte;var FirstText,SecondText:string):boolean;'
BODY = 'begin FirstText[0]:=#90; result:=FirstText[Count]=SecondText[Count]; end;'


class VarStringLiteralTests(unittest.TestCase):
    def convert(self, call="if Match(5,'EHLO!',InputText) then Flag:=1;", body=BODY, header=HEADER):
        owner = 'unit Checks; '+header+'implementation '+header+body+'end.'
        caller = 'program Probe; uses Checks; var InputText:string[8]; Flag:byte; begin '+call+' end.'
        paths = ['Probe.mpas','Checks.mpas']
        context = StringProject([caller,owner],paths)
        return translate(caller,paths[0],project_string_storage=context,project_routines=['match'])[0]

    def test_exact_capacity_and_wrapper_reuse(self):
        code = self.convert("if Match(5,'EHLO!',InputText) then Flag:=1; "
                            "if Match(5,'OTHER',InputText) then Flag:=2;")
        self.assertIn('var Buffer: array[0..5] of System.Byte',code)
        self.assertIn("if __APCStringLiteral0(5,'EHLO!',InputText)",code)
        self.assertIn("if __APCStringLiteral0(5,'OTHER',InputText)",code)
        self.assertEqual(code.count('function __APCStringLiteral'),1)

    def test_reject_out_of_bounds_and_escaping_addresses(self):
        for body in ('begin Saved:=@FirstText[0]; result:=true; end;',
                     'begin Sink(FirstText[0]); result:=true; end;',
                     'begin result:=FirstText[6]=0; end;',
                     'begin Count:=255; result:=FirstText[Count]=0; end;'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError,'MP016.*bounded accesses'):
                self.convert(body=body)

    def packet(self, body):
        header = 'procedure Packet(var Text:string; Payload:^byte; Count:dword);'
        source = "program Probe; uses Packets; var Value:byte; begin Packet('VER=',@Value,1); end."
        owner = 'unit Packets; '+header+'implementation '+header+body+'end.'
        paths = ['Probe.mpas','Packets.mpas']
        context = StringProject([source,owner],paths)
        code,_ = translate(source,paths[0],project_string_storage=context)
        return code

    def test_packet_literal_without_any_declared_string_in_caller(self):
        code = self.packet('begin Text[0]:=#90; end; ')
        self.assertIn("__APCStringLiteral0('VER=',@Value,1)",code)

    def test_observed_compare_and_terminated_scan_loops(self):
        compare = ('var I:byte; begin result:=true; for I:=0 to Count-1 do '
                   'result:=result and (FirstText[I]=SecondText[I]); end; ')
        self.assertIn('__APCStringLiteral0',self.convert(body=compare))
        scan = ('var I:word; B:byte; begin I:=0; while Text[I]<>0 do begin '
                'B:=Text[I]; Inc(I); end; end; ')
        self.assertIn('__APCStringLiteral0',self.packet(scan))
        self.assertIn('__APCStringLiteral0',self.packet(scan.replace('<>0','')))

    def test_reject_unsound_packet_indices(self):
        scan = ('var I:word; B:byte; begin I:=0; while Text[I]<>0 do begin '
                'B:=Text[I]; Inc(I); end; end; ')
        for body in ('var I:word; begin I:=255; Text[I]:=#90; end; ',
                     scan.replace('I:=0;', 'I:=255;'),
                     scan.replace('I:=0;', 'if Count=0 then I:=0;'),
                     scan.replace('Inc(I);', 'Inc(I); Inc(I);'),
                     scan.replace('I:=0;', 'Text[4]:=#90; I:=0;')):
            with self.subTest(body=body),self.assertRaisesRegex(CompatibilityError,'MP016.*bounded accesses'):
                self.packet(body)

    def test_unverified_modes_and_call_patterns_stay_guarded(self):
        for call,header in (
            ("if Match(6,'EHLO!',InputText) then Flag:=1;",HEADER),
            ("if Match(5,InputText,'EHLO!') then Flag:=1;",HEADER),
            ("if Checks.Match(5,'EHLO!',InputText) then Flag:=1;",HEADER),
            ("if Match(5,'EHLO!',InputText) then Flag:=1;",HEADER.replace('var','const')),
        ):
            with self.subTest(call=call,header=header), self.assertRaisesRegex(CompatibilityError,'MP00[1-9]|MP016'):
                self.convert(call,header=header)

    def test_local_wrapper_is_declared_between_callee_and_caller(self):
        source = ("unit Probe; procedure Send; implementation var Value:byte; "
                  "procedure Packet(var Text:string; Payload:^byte; Count:dword); "
                  "begin Text[0]:=#90; end; "
                  "procedure Send; begin Packet('STB',@Value,1); end; end.")
        code,_ = translate(source)
        body = code.index('Text[0]:=System.Byte(90)')
        helper = code.index('procedure __APCStringLiteral0')
        caller = code.rindex('procedure Send;')
        self.assertLess(body,helper)
        self.assertLess(helper,caller)
        self.assertIn("__APCStringLiteral0('STB',@Value,1)",code)

    def test_local_body_keeps_escape_and_scope_guards(self):
        prefix = ('program Probe; var Value:byte; Saved:^byte; '
                  'procedure Packet(var Text:string; Payload:^byte; Count:dword); ')
        call = "begin Packet('STB',@Value,1); end."
        for body,reason in (('begin Saved:=@Text[0]; end; ','MP016.*bounded accesses'),
                            ("begin Packet('STB',Payload,Count); end; ",'MP001'),
                            ('var I:word; begin I:=255; Text[I]:=#90; end; ','MP016.*bounded accesses')):
            with self.subTest(body=body),self.assertRaisesRegex(CompatibilityError,reason):
                translate(prefix+body+call)


if __name__ == '__main__':
    unittest.main()
