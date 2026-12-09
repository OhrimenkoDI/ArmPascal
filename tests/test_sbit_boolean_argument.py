import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit StatusPort; var MainStatus:DWord; absolute $2000F000; '
         'Flag:sbit at MainStatus.7; implementation end.')
SIGNATURE = 'procedure Calc(var Source,Destination:string; Count:byte; Flag:boolean);'
PEER = 'unit CRCProbe; '+SIGNATURE+'implementation '+SIGNATURE+'begin end; end.'


class SBitBooleanArgumentTests(unittest.TestCase):
    def convert(self, call='Calc(A,B,N-8,Flag=1);', peer=PEER, extra='', imports='StatusPort,CRCProbe'):
        source = f'program Probe; uses {imports}; var A,B:string[8]; N:byte; {extra} begin {call} end.'
        paths = ['Probe.mpas','StatusPort.mpas','CRCProbe.mpas']
        project = StringProject([source,OWNER,peer],paths)
        return translate(source,paths[0],target='STM32F767ZI',project_string_storage=project,project_routines=['calc'])[0]

    def test_integer_value_formals_accept_only_a_byte_literal_and_a_bare_ram_bit(self):
        signature = 'procedure Add(Channel:Byte; Sample:Integer);'
        unit = 'unit CRCProbe; '+signature+'implementation '+signature+'begin end; end.'
        args = {'peer':unit}
        self.assertIn('Add(23,System.SmallInt(APCReadRAMBit($2000F000, 32, 7)))',
                      self.convert(call='Add(23,Flag);',**args))
        for call, owner in (('Add(256,Flag);',unit), ('Add(N,Flag);',unit),
                            ('Add(23,not Flag);',unit), ('Add(23,Flag);',unit.replace('Sample:', 'var Sample:'))):
            with self.subTest(call=call,owner=owner), self.assertRaisesRegex(CompatibilityError,'MP022'):
                self.convert(call=call,peer=owner)

    def test_exact_imported_procedure_comparisons(self):
        self.assertIn('Calc(A,B,N-8,(APCReadRAMBit($2000F000, 32, 7) = $1))',self.convert())
        self.assertIn('Calc(A,B,MikroStringLength(A),(APCReadRAMBit($2000F000, 32, 7) = $0))',
                      self.convert(call='Calc(A,B,Length(A),Flag=0);'))

    def test_bare_nonboolean_and_unverified_uses_remain_rejected(self):
        for kwargs in (
            {'call':'Calc(A,B,N,Flag);'}, {'call':'Calc(A,B,N,Flag=2);'},
            {'call':'Calc(A,B,N,Flag=1 and Flag=0);'},
            {'call':'Calc(A,B,Change(),Flag=1);'},
            {'call':'Calc(A,B,Change,Flag=1);','extra':'function Change:byte;begin result:=0; end;'},
            {'peer':PEER.replace('Flag:boolean','var Flag:boolean')},
            {'peer':PEER.replace('Flag:boolean','Flag:byte')},
            {'peer':PEER.replace('unit CRCProbe;','unit CRCProbe; type Boolean=word;')},
            {'extra':'procedure Calc; begin end;'}, {'imports':'StatusPort'},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(CompatibilityError,'MP022'):
                self.convert(**kwargs)


if __name__ == '__main__':
    unittest.main()
