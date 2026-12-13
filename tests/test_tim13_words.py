"""TIM13 assignments on the STM32H743VI timer profile."""
import unittest
from compat.frontend import translate, CompatibilityError
from compat.h7_timer_registers import REGISTERS


def render(body, decl='', target='STM32H743VI', libraries=('timer-registers-h7',)):
    return translate(f'program T; {decl} begin {body}; end.', 'T.mpas', target=target,
                     libraries=libraries)[0]


class TIM13Tests(unittest.TestCase):
    def reject(self, body, decl='', code='MP022'):
        with self.assertRaises(CompatibilityError) as error:
            render(body, decl)
        self.assertEqual(error.exception.code,code)

    def test_offsets(self):
        names = ('CR1','DIER','SR','EGR','CCMR1_Output','CCER','CNT','PSC','ARR','CCR1')
        offsets = (0,12,16,20,24,32,36,40,44,52)
        self.assertEqual({name:addr for name,addr in REGISTERS.items() if name.startswith('tim13_')},
                         {'tim13_'+n.lower():0x40001c00+v for n,v in zip(names,offsets)})

    def test_counter_constants(self):
        for suffix in ('PSC','ARR','CNT','CCR1'):
            for value in ('0','65535','$FFFF','Bound'):
                reg = 'TIM13_'+suffix
                code = render(f'{reg}:={value}','const Bound=65535;')
                self.assertIn(f'MikroCompat.__APCVolatileStore32(@MikroTimerRegistersH7.{reg},{value})',code)
                self.assertNotIn('__APCVolatileLoad32',code)
            for rhs in ('65536','$10000','-1','1+2','Unknown','X'):
                self.reject(f'TIM13_{suffix}:={rhs}','var X:DWord;')
        self.reject('TIM13_PSC:=K','const K=65536;')
        self.reject('TIM13_ARR:=K','const K:Word=4;')

    def test_control_and_event(self):
        for suffix in ('CCER','CCMR1_Output','DIER','SR','CR1'):
            code = render('TIM13_'+suffix+':=0')
            self.assertEqual(code.count('__APCVolatileStore32'),1)
            self.assertNotIn('__APCVolatileLoad32',code)
            self.reject('TIM13_'+suffix+':=1')
        self.assertNotIn('__APCVolatileLoad32', render('TIM13_EGR:=1'))
        for source in ('TIM13_EGR:=0','TIM13_EGR:=2','X:=TIM13_EGR','X:=TIM13_CNT',
                       'Write(@TIM13_PSC)','TIM13_CR1.CEN:=1','X.TIM13_SR:=0'):
            self.reject(source,'var X:DWord;')

    def test_masks_and_reads(self):
        for bit,mask in [('CEN_TIM13_CR1',1),('ARPE_TIM13_CR1',128),('CC1E_TIM13_CCER',1),
                         ('OC1PE_TIM13_CCMR1_Output',8),('OC1M1_TIM13_CCMR1_Output',32),
                         ('OC1M2_TIM13_CCMR1_Output',64),('TIM13EN',128),('TIM13RST',128)]:
            name = bit+'_bit'
            code = render(name+':=1')
            self.assertEqual(code.count('__APCVolatileLoad32'), 2 if bit=='TIM13EN' else 1)
            self.assertEqual(code.count('__APCVolatileStore32'),1)
            self.assertIn(f'or ${mask:X}',code)
            self.assertIn(f'and not System.LongWord(${mask:X})', render(name+':=0'))
            self.reject(name+':=2')
            self.reject('X:='+name,'var X:Byte;')
        self.assertIn('RCC_APB1LENR) and $80',render('while not TIM13EN_bit do nop'))

    def test_scope_and_profile(self):
        self.reject('TIM13_PSC:=1','var TIM13_PSC:Word;', 'MP023')
        self.reject('TIM13_PSC:=1','uses Missing;')
        self.reject('TIM13_PSC:=1','var MikroCompat:Word;')
        self.assertNotIn('__APCVolatile',render('TIM13_PSC:=1','var TIM13_PSC:Word;',libraries=()))
        with self.assertRaisesRegex(ValueError,'LIB001'):
            render('TIM13_PSC:=0',target='STM32H723ZG')
