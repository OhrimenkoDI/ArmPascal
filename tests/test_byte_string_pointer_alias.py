import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


HEADER = 'procedure Store(var A,B:Byte; SourcePort,DestPort:Word; Payload:^Byte; Count:Word);'
SINK = 'unit Sink; '+HEADER+'implementation '+HEADER+'begin end; end.'
BRIDGE = '''unit Bridge;
uses Sink;
procedure Send(Payload:^Byte; Count:DWord);
implementation
var A,B:Byte;
procedure Send(Payload:^Byte; Count:DWord);
var DataAlias:^string[1];
begin
  DataAlias:=Payload;
  Store(A,B,1,2,DataAlias,Count);
end;
end.
'''


class ByteStringPointerAliasTests(unittest.TestCase):
    def convert(self, source=BRIDGE, sink=SINK):
        paths = ['Bridge.mpas','Sink.mpas']
        context = StringProject([source,sink],paths)
        return translate(source,paths[0],project_string_storage=context,target='STM32F767ZI')[0]

    def test_exact_value_forwarding_and_unused_alias(self):
        code = self.convert()
        self.assertIn('DataAlias:System.PByte;',code)
        self.assertIn('DataAlias:=Payload;',code)
        self.assertIn('Store(A,B,1,2,DataAlias,Count)',code)
        self.assertIn('DataAlias:System.PByte;',self.convert(BRIDGE.replace('Store(A,B,1,2,DataAlias,Count);','')))

    def test_pointer_uses_and_assignments_are_checked(self):
        for source,sink in (
            (BRIDGE.replace('DataAlias:=Payload;', 'A:=1; DataAlias:=Payload;'),SINK),
            (BRIDGE.replace('DataAlias:=Payload;', 'DataAlias:=@A;'),SINK),
            (BRIDGE.replace('Store(A,B,1,2,DataAlias,Count);','A:=DataAlias^;'),SINK),
            (BRIDGE.replace('Store(A,B,1,2,DataAlias,Count);','Store(A,B,1,2,@DataAlias,Count);'),SINK),
            (BRIDGE.replace('Store(A,B,1,2,DataAlias,Count);','Sink.Store(A,B,1,2,DataAlias,Count);'),SINK),
            (BRIDGE,SINK.replace('Payload:^Byte','var Payload:^Byte')),
            (BRIDGE.replace('Send(Payload:^Byte','Send(var Payload:^Byte'),SINK),
        ):
            with self.subTest(source=source,sink=sink),self.assertRaisesRegex(CompatibilityError,'MP018'):
                self.convert(source,sink)

    def test_other_string_pointer_lengths_stay_unverified(self):
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            self.convert(BRIDGE.replace('string[1]','string[2]'))


if __name__ == '__main__':
    unittest.main()
