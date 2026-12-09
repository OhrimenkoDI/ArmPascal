import unittest
import tempfile
from pathlib import Path
import apc
from compat.frontend import translate,CompatibilityError
from compat.interrupts import InterruptProject,render_startup,vector_table
from compat.armbuild import board_sources
from compat.targets import get_target


def handler(name='H',vector='IVT_INT_TIM2',body='begin end;'):
    return f'procedure {name}(); iv {vector}; ics ICS_AUTO; {body}'


class InterruptTests(unittest.TestCase):
    def plan(self,source,target='STM32F401CC'):
        return InterruptProject([source],['P.mpas'],target)

    def test_program_comments_case_and_metadata(self):
        text='program P;'+handler(body='var X:word;begin X:=1;case X of 1:begin X:=2;end;end;end;')+'begin end.'
        text=text.replace('iv IVT','iV { binding } IVT')
        plan=self.plan(text);edits,allowed,bindings=plan.context(text,'P.mpas','STM32F401CC')
        self.assertEqual(len(edits),1);self.assertEqual(len(allowed),2)
        self.assertEqual(bindings[0]['vectorIndex'],44);self.assertEqual(bindings[0]['symbol'],'APC_ISR_44')
        with self.assertRaises(ValueError):plan.context(text+' ','P.mpas','STM32F401CC')

    def test_unit_prototype_and_multiple_modules(self):
        a='program P;uses U;'+handler('T','IVT_INT_SysTick')+'begin end.'
        b='unit U;procedure H;implementation '+handler()+'end.'
        plan=InterruptProject([a,b],['P','U'],'STM32F401RE')
        self.assertEqual([x['vectorIndex'] for x in plan.report()],[15,44])

    def test_local_record_and_unrelated_parameter_function(self):
        text='program P;function F(X:word):word;begin result:=X;end;'+handler(body='var R:record X:word;end;begin R.X:=F(1);end;')+'begin end.'
        self.assertEqual(len(self.plan(text).bindings),1)

    def test_rejections(self):
        bad=[
            handler(vector='44'),handler(vector='IVT_INT_WRONG'),handler(vector='IVT_INT_RESERVED1'),
            handler(vector='IVT_INT_NMI'),handler(vector='IVT_INT_HardFault'),handler(vector='IVT_INT_PendSV'),
            handler().replace('ICS_AUTO','ICS_OFF'),handler().replace('H()','H(X:word)'),
            handler().replace('procedure H()','function H:word'),
            handler().replace('ics ICS_AUTO;',''),handler().replace('iv IVT_INT_TIM2;',''),
            handler()+handler('Other'),handler()+ 'procedure H;begin end;',
            'procedure Parent;'+handler()+'begin end;',
            'type R=record '+handler()+'end;',
            'procedure H;forward;'+handler(),
            handler().replace('begin end;','procedure Inner;begin end;begin end;'),
            handler().replace('ics ICS_AUTO;','ics ICS_AUTO; public name \'X\';'),
            handler().replace('ics ICS_AUTO;','ics ICS_AUTO; nostackframe;'),
            handler().replace('ics ICS_AUTO;','ics ICS_AUTO; safecall;'),
            handler().replace('procedure H()','procedure T.H'),
            handler().replace('begin end;','begin iv IVT_INT_TIM3;end;'),
        ]
        for body in bad:
            with self.subTest(body=body),self.assertRaises(CompatibilityError) as c:self.plan('program P;'+body+'begin end.')
            self.assertEqual(c.exception.code,'MP004')

    def test_public_binding_and_mismatched_prototype(self):
        for text in ['unit U;'+handler()+'implementation end;',
                     'unit U;function H:word;implementation '+handler()+'end;',
                     'unit U;procedure H;procedure H;implementation '+handler()+'end;']:
            with self.subTest(text=text),self.assertRaises(CompatibilityError):self.plan(text)

    def test_duplicate_vector_across_units(self):
        with self.assertRaises(CompatibilityError):
            InterruptProject(['unit A;implementation '+handler()+'end;',
                              'unit B;implementation '+handler('B')+'end.'],['A','B'],'STM32F401RC')

    def test_reserved_names_and_shadowed_constants(self):
        for declaration in ['var APC_ISR_44:word;', 'procedure APC_ENTRY_44;begin end;',
                            'const IVT_INT_TIM2=45;', 'var IVT_INT_TIM2:word;',
                            'type E=(IVT_INT_TIM2,Other);','const ICS_AUTO=0;']:
            with self.subTest(declaration=declaration),self.assertRaises(CompatibilityError):
                self.plan('program P;'+declaration+handler()+'begin end.')
        with self.assertRaises(CompatibilityError):
            InterruptProject(['program P;uses U;'+handler()+'begin end.',
                              'unit U;const IVT_INT_TIM2=45;implementation end.'],['P','U'],'STM32F401CC')

    def test_wrong_target_and_no_binding(self):
        for target in (None,'STM32G030F6','STM32H723ZG'):
            with self.subTest(target=target),self.assertRaises(CompatibilityError):self.plan('program P;'+handler()+'begin end.',target)
        text="program P;{ iv IVT_INT_TIM2; }begin end."
        self.assertEqual(self.plan(text,None).report(),[])

    def test_actual_frontend_and_scope_lowering(self):
        text='program P;'+handler(body='var X:word;begin X:=0;X.15:=1;end;')+'begin end.'
        code,mapping=translate(text,target='STM32F401CC')
        self.assertIn("public name 'APC_ISR_44';",code)
        self.assertIn('APCWriteRAMBit',code)
        self.assertEqual(mapping['interrupts'][0]['vectorIndex'],44)

    def test_table_and_startup_guards(self):
        for name in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            rows=vector_table(name);self.assertEqual([r['vectorIndex'] for r in rows],list(range(2,101)))
        target=get_target('STM32F401CC');source=board_sources(target)[0]
        bindings=self.plan('program P;'+handler()+'begin end.').report()
        text=render_startup(target,source,bindings)
        self.assertIn('.word APC_ENTRY_44',text);self.assertIn('bl APC_ISR_44',text)
        for field,value in [('vectorIndex',7),('vectorIndex',3),('vectorIndex',True),('symbol','Injected'),('policy','ICS_OFF')]:
            broken=[dict(bindings[0],**{field:value})]
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):render_startup(target,source,broken)
        with self.assertRaises(ValueError):render_startup(target,source,bindings+bindings)

    def test_f767_vector_names_and_reserved_slots(self):
        target = get_target('STM32F767ZI')
        rows = vector_table(target.name)
        self.assertEqual([row['vectorIndex'] for row in rows], list(range(2, 126)))
        for vector, index in [('IVT_INT_TIM4', 46), ('IVT_INT_ETH', 77), ('IVT_INT_OTG_RNG', 96)]:
            plan = self.plan('program P;' + handler(vector=vector) + 'begin end.', target.name)
            self.assertEqual(plan.report()[0]['vectorIndex'], index)
            startup = render_startup(target, board_sources(target)[0], plan.report())
            self.assertIn('.cpu cortex-m7', startup)
            self.assertIn(f'.word APC_ENTRY_{index}', startup)
        for vector in ('IVT_INT_CRYP', 'IVT_INT_DSIHOST'):
            with self.subTest(vector=vector), self.assertRaisesRegex(CompatibilityError, 'Reserved vector'):
                self.plan('program P;' + handler(vector=vector) + 'begin end.', target.name)

    def test_h743_vectors_follow_device_slots_and_aliases(self):
        target = get_target('STM32H743VI')
        rows = vector_table(target.name)
        self.assertEqual([row['vectorIndex'] for row in rows], list(range(2, 166)))
        self.assertEqual(tuple(row['vectorIndex']-16 for row in rows
                               if row['vectorIndex']>=16 and row['stHandler']=='0'),
                         target.reserved_irqs)
        for vector, index in [('IVT_INT_TIM17', 134), ('IVT_INT_MDIOS_WKUP', 135),
                              ('IVT_INT_BDMA_CH0', 145), ('IVT_INT_OTG_FS', 117),
                              ('IVT_INT_ECC', 161)]:
            with self.subTest(vector=vector):
                plan = self.plan('program P;'+handler(vector=vector)+'begin end.', target.name)
                self.assertEqual(plan.report()[0]['vectorIndex'], index)
                self.assertEqual(plan.report()[0]['vectorName'], vector)
        for vector in ('IVT_INT_CRYP', 'IVT_INT_RAMECC3', 'IVT_INT_RESERVED_SLOT_95'):
            with self.subTest(vector=vector), self.assertRaises(CompatibilityError):
                self.plan('program P;'+handler(vector=vector)+'begin end.', target.name)

    def test_f767_irq_org_preserves_validated_layout_metadata(self):
        def source(value):
            return ('unit U;implementation '+handler(vector='IVT_INT_TIM1_UP_TIM10',
                    body=f'org {value}; begin end;')+'end.')
        for value in ('0x08001000','$08001000','134221824'):
            with self.subTest(value=value):
                plan=self.plan(source(value),'STM32F767ZI')
                edits,allowed,bindings=plan.context(source(value),'P.mpas','STM32F767ZI')
                self.assertEqual(len(edits),1)
                self.assertEqual(len(allowed),3)
                self.assertEqual(bindings[0]['orgAddress'],0x08001000)
        for value in ('0x08001002','0x080001F4','0x08200000','StartAddr','$08001000+4','1.0','-4'):
            with self.subTest(value=value),self.assertRaisesRegex(CompatibilityError,'Interrupt ORG'):
                self.plan(source(value),'STM32F767ZI')
        with self.assertRaisesRegex(CompatibilityError,'Interrupt ORG'):
            self.plan(source('0x08001000'),'STM32F401RC')
        with self.assertRaisesRegex(CompatibilityError,'Interrupt ORG'):
            self.plan('program P;'+handler(body='org $08001000; begin end;')+'begin end.','STM32F767ZI')
        second=source('0x08001000').replace('unit U;','unit V;').replace('IVT_INT_TIM1_UP_TIM10','IVT_INT_TIM4')
        with self.assertRaisesRegex(CompatibilityError,'Duplicate interrupt ORG'):
            InterruptProject([source('0x08001000'),second],['U.mpas','V.mpas'],'STM32F767ZI')

    def test_backend_does_not_ignore_unsupported_target(self):
        from compat.armbuild import build
        for target in ('STM32G030F6','STM32F407VG'):
            with self.subTest(target=target),self.assertRaises(ValueError):
                build({'target':target,'interruptBindings':[{'vectorIndex':44}]},'release',None)

    def test_failed_project_binding_removes_old_build_marker(self):
        with tempfile.TemporaryDirectory(dir=apc.ROOT/'build',prefix='irq-negative-') as name:
            root=Path(name);source=root/'BadIRQ.mpas';out=root/'output';out.mkdir()
            source.write_bytes(('program BadIRQ;'+handler()+handler('Other')+'begin end.').encode('ascii'))
            marker=out/'build-result.json';marker.write_text('{"status":"passed"}')
            with self.assertRaises(CompatibilityError):apc.build(source,[],out,'release',target='STM32F401CC')
            self.assertFalse(marker.exists());self.assertFalse((out/'generated').exists())


if __name__=='__main__':unittest.main()
