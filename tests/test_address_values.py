"""Static scope and target checks for the H743 DWord address conversion."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.frontend import CompatibilityError, original_location, translate
from compat.string_project import StringProject


TARGET = 'STM32H743VI'
LOCALS = 'P:^Byte; Q:^DWord; V,W:DWord;'
DIRECT = 'P:=Address; Q:=Address; memcpy(@V,Address,4);'
COMPUTED = 'memcpy(@W,GetAddress(0)+4,4);'
FUNCTION = 'function GetAddress(Key:Byte):DWord;\nbegin Result:=0; end;'
CONVERSION = re.compile(r'\bSystem\s*\.\s*(?:PByte|PLongWord|Pointer)\s*\(', re.I)


def program(body=DIRECT, *, parameters='Address:DWord', locals_=LOCALS, declarations='', helper='', uses=''):
    header = 'procedure Probe'+('('+parameters+')' if parameters else '')+';'
    return ('program AddressProbe;\n'+uses+'\n'+declarations+'\n'+helper+'\n'+header+
            '\nvar '+locals_+'\nbegin\n  '+body+'\nend;\nbegin end.\n')


def convert(source, *, target=TARGET, units=()):
    paths = ['AddressProbe.mpas', *(u.split()[1].rstrip(';')+'.mpas' for u in units)]
    project = StringProject([source, *units], paths)
    return translate(source, paths[0], target=target, project_string_storage=project)


class AddressValueTests(unittest.TestCase):
    def no_cast(self, source, **options):
        code, _ = convert(source, **options)
        self.assertNotRegex(code, CONVERSION)

    def test_locally_bound_dword_address_and_function_offset(self):
        for parameters, locals_ in (('Address:DWord', LOCALS), ('', LOCALS+' Address:DWord;')):
            with self.subTest(parameters=parameters):
                code, _ = convert(program(DIRECT+' '+COMPUTED, parameters=parameters, locals_=locals_, helper=FUNCTION))
                compact = ''.join(code.split()).lower()
                self.assertIn('p:=system.pbyte(address);', compact)
                self.assertIn('q:=system.plongword(address);', compact)
                self.assertIn('mikromemcpy(@v,system.pointer(address),4);', compact)
                self.assertIn('mikromemcpy(@w,system.pointer(getaddress(0)+4),4);', compact)
                self.assertEqual(len(CONVERSION.findall(code)), 4)

    def test_subsequent_source_position_and_argument_order(self):
        source = program('P:=Address; memcpy(@V,Address,Address); MissingName:=0;')
        code, mapping = convert(source)
        self.assertIn('MikroMemcpy(@V,System.Pointer(Address),Address)', code)

        def position(text):
            prefix = text[:text.index('MissingName')]
            return prefix.count('\n')+1, len(prefix.rsplit('\n', 1)[-1])+1

        self.assertEqual(original_location(mapping, *position(code)), position(source))

    def test_h743_only(self):
        source = program(DIRECT+' '+COMPUTED, helper=FUNCTION)
        for target in (None, 'STM32H750VB', 'STM32F767ZI', 'STM32F401CC', 'STM32G030F6'):
            with self.subTest(target=target):
                self.no_cast(source, target=target)

    def test_neither_global_nor_reference_nor_unresolved_address(self):
        for parameters in ('', 'var Address:DWord', 'const Address:DWord', 'Address:Word', 'Address:LongInt',
                           'Address:Byte', 'Address:Real', 'Address:^DWord'):
            with self.subTest(parameters=parameters):
                self.no_cast(program(parameters=parameters))
        self.no_cast(program(parameters='', declarations='var Address:DWord;'))
        self.no_cast(program(parameters='Address:TAddress', declarations='type TAddress=DWord;'))

    def test_pointer_must_be_a_local_direct_declaration(self):
        for kind in ('^Word', '^Real', 'Word', 'DWord', 'Byte'):
            with self.subTest(kind=kind):
                self.no_cast(program('P:=Address;', locals_='P:'+kind+';'))
        self.no_cast(program('P:=Address;', declarations='var P:^Byte;', locals_='V:DWord;'))
        self.no_cast(program('P:=Address;', parameters='Address:DWord; var P:^Byte', locals_='V:DWord;'))
        self.no_cast(program('P:=Address;', declarations='type TPtr=^Byte;', locals_='P:TPtr;'))

    def test_scope_and_shadowing(self):
        self.no_cast(program(parameters='Address:Word', declarations='var Address:DWord;'))
        self.no_cast(program(parameters='', helper='procedure Elsewhere(Address:DWord); begin end;'))
        for declaration in ('var System:Word;', 'type TNames=(First,System,Last);',
                            'type TNames=(First,DWord,Last);', 'type TNames=(First,Address,Last);'):
            with self.subTest(declaration=declaration):
                self.no_cast(program(declarations=declaration))
        self.no_cast(program('P:=Address;', declarations='type TNames=(First,P,Last);'))
        for declaration in ('type Byte=Word;', 'type DWord=Word;'):
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompatibilityError, 'MP018'):
                convert(program(declarations=declaration))

    def test_no_implicit_arithmetic_on_a_scalar_address(self):
        for expr in ('Address+4', 'Address-1', 'Address*2', 'Address shl 1', '4+Address', '0'):
            with self.subTest(expr=expr):
                self.no_cast(program(DIRECT.replace('Address', expr)))
        self.no_cast(program('P:=GetAddress(0)+4;', helper=FUNCTION))

    def test_reject_unproven_call_signature(self):
        for declaration in ('Key:Word', 'var Key:Byte', 'Key:Real', 'Key:Byte; Other:Byte'):
            with self.subTest(declaration=declaration):
                self.no_cast(program(COMPUTED, helper=FUNCTION.replace('Key:Byte', declaration)))
        self.no_cast(program(COMPUTED, helper=FUNCTION.replace(':DWord;', ':Word;')))
        self.no_cast(program(COMPUTED))

    def test_byte_argument_and_named_offset_once(self):
        for key in ('Index', '255'):
            call = f'memcpy(@W,GetAddress({key})+Offset,4);'
            with self.subTest(key=key):
                code, _ = convert(program(call, helper=FUNCTION, parameters='Index:Byte', declarations='const Offset=4;'))
                self.assertIn(f'MikroMemcpy(@W,System.Pointer(GetAddress({key})+Offset),4);', code)
                self.assertEqual(code.count(f'GetAddress({key})'), 1)
        for key in ('256', '-1', 'Missing', 'Address', '0.5'):
            with self.subTest(key=key):
                self.no_cast(program(COMPUTED.replace('(0)', '('+key+')'), helper=FUNCTION))

    def test_unproven_or_shadowed_offset(self):
        call = COMPUTED.replace('+4', '+Offset')
        for declaration in ('', 'const Offset=4.5;', 'const Offset:DWord=4;', 'type E=(Zero,Offset);'):
            with self.subTest(declaration=declaration):
                self.no_cast(program(call, helper=FUNCTION, declarations=declaration))
        self.no_cast(program(call, helper=FUNCTION, declarations='const Offset=4;', locals_=LOCALS+' Offset:Word;'))
        self.no_cast(program(call, helper=FUNCTION, declarations='const Offset=4;', parameters='Offset:DWord'))

    def test_key_and_function_bindings(self):
        call = COMPUTED.replace('(0)', '(Index)')
        for parameters in ('var Index:Byte', 'const Index:Byte', 'Index:Word'):
            with self.subTest(parameters=parameters):
                self.no_cast(program(call, helper=FUNCTION, parameters=parameters))
        self.no_cast(program(call, helper=FUNCTION, declarations='var Index:Byte;'))
        self.no_cast(program(COMPUTED, helper=FUNCTION, locals_=LOCALS+' GetAddress:DWord;'))
        self.no_cast(program(COMPUTED, helper=FUNCTION, declarations='type Axis=(First,GetAddress);'))
        other = 'unit Foreign; function GetAddress(Key:Byte):DWord; implementation '+FUNCTION+' end.'
        self.no_cast(program(COMPUTED, helper=FUNCTION, uses='uses Foreign;'), units=(other,))

    def test_function_and_offset_must_be_a_complete_source_argument(self):
        for expr in ('GetAddress(0)*4', 'GetAddress(0)+4+1', 'GetAddress(0)+Address',
                     'GetAddress(0)+1.5', 'GetAddress(0,1)+4', 'GetAddress(Address+1)+4'):
            with self.subTest(expr=expr):
                self.no_cast(program('memcpy(@W,'+expr+',4);', helper=FUNCTION))
        self.no_cast(program('memcpy(Address,@V,4);'))
        self.no_cast(program('memcpy(@W,@V,Address);'))
        self.no_cast(program('memcpy(@V,Address);'))
        self.no_cast(program('memcpy(@V,Address,4,0);'))
        self.no_cast(program('P^:=Address;'))

    def test_comments_and_statement_boundaries_are_preserved(self):
        body = 'if Address=0 then P:={keep}Address else Q:=Address; '+COMPUTED.replace('+4', '+{note}4')
        code, _ = convert(program(body, helper=FUNCTION))
        self.assertIn('P:={keep}System.PByte(Address) else Q:=System.PLongWord(Address);', code)
        self.assertIn('System.Pointer(GetAddress(0)+{note}4)', code)

    def test_existing_explicit_casts_are_not_wrapped_again(self):
        code, _ = convert(program('P:=^Byte(@V); Q:=^DWord(Address);'))
        self.assertIn('P:=System.PByte(@V); Q:=System.PLongWord(Address);', code)
        self.assertEqual(len(CONVERSION.findall(code)), 2)

    def test_with_and_record_field_do_not_bind_to_local_names(self):
        record = 'type TState=record P:^Byte; Address:DWord; end;'
        for statement in ('State.P:=Address;', 'P:=State.Address;', 'with State do begin '+DIRECT+' end;'):
            with self.subTest(statement=statement):
                self.no_cast(program(statement, declarations=record, locals_=LOCALS+' State:TState;'))

    def test_shadowed_memcpy_and_unknown_import(self):
        call = 'memcpy(@V,Address,4);'
        declaration = 'procedure memcpy(Dst:Pointer; Src,Count:DWord);'
        helper = declaration+' begin end;'
        with self.assertRaisesRegex(CompatibilityError, 'MP013'):
            convert(program(call, helper=helper))
        unit = 'unit Memory; '+declaration+' implementation '+helper+' end.'
        self.no_cast(program(call, uses='uses Memory;'), units=(unit,))
        self.no_cast(program(uses='uses Missing;'))
        self.no_cast(program(uses='uses Memory;'), units=('unit Memory; implementation end.',)*2)
        self.no_cast(program(uses='uses Memory;'),
                     units=('unit Memory; var System: Word; implementation end.',))


if __name__ == '__main__':
    unittest.main()
