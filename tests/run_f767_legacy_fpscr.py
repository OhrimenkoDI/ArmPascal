"""Confirm archive and compiler startup FPSCR in both verified F767 layouts."""

import argparse
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
import struct

from unicorn.arm_const import (UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC, UC_ARM_REG_FPSCR,
                               UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP)

import apc
from audit_goz_g2t_reset import ENABLE_FPU as G2T_ENABLE
from audit_goz_shuttle_arpr import ENABLE as SHUTTLE_ENABLE, ENABLE_END as SHUTTLE_END
from audit_shuttle_mainvar import LISTING as SHUTTLE_LISTING, LISTING_SHA as SHUTTLE_SHA
from compat.startup_fpscr import LEGACY_FPSCR_SET_BITS
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_goz_g2t_dtcm_profile import fixtures as g2t_fixtures
from run_goz_g2t_irq_org import LISTING as G2T_LISTING, LISTING_SHA as G2T_SHA
from run_goz_shuttle_dtcm_profile import fixtures as shuttle_fixtures
from run_goz_shuttle_timer_predicates import native


WORK = apc.ROOT / 'build/f767-legacy-fpscr'
TARGET = 'STM32F767ZI'
ARCHIVE = {
    'goz-g2t': (G2T_ENABLE,G2T_ENABLE+52,G2T_LISTING,G2T_SHA),
    'goz-shuttle': (SHUTTLE_ENABLE,SHUTTLE_END,SHUTTLE_LISTING,SHUTTLE_SHA),
}
SEEDS = (0,0x01000010,0x02000001,0x00800000)


def startup(image, entry, stop, initial, *, stack=None):
    cpu = build_machine(image)
    if stack is not None:
        cpu.reg_write(UC_ARM_REG_SP,stack)
    if initial:
        seed_code = 0x0801FE00
        cpu.reg_write(UC_ARM_REG_C1_C0_2,0xF00000)
        cpu.reg_write(UC_ARM_REG_FPEXC,1<<30)
        cpu.mem_write(seed_code,bytes.fromhex('e1 ee 10 0a'))  # vmsr fpscr, r0
        cpu.reg_write(UC_ARM_REG_R0,initial)
        cpu.emu_start(seed_code|1,seed_code+4,count=1)
    assert cpu.reg_read(UC_ARM_REG_FPSCR)==initial
    cpu.emu_start(entry|1,stop,count=30000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop
    return cpu.reg_read(UC_ARM_REG_FPSCR)


def archive():
    for layout,(entry,end,listing,checksum) in ARCHIVE.items():
        image = native({'enable-fpu':(entry,end,())},listing=listing,checksum=checksum)
        for initial in SEEDS:
            assert startup(image,entry,EXIT,initial)==initial|LEGACY_FPSCR_SET_BITS
        print(layout,'archive',len(SEEDS),'FPSCR patterns match')


def compile_and_verify(*, compile_probes):
    if compile_probes:
        g2t_main,g2t_units,*_ = g2t_fixtures()
        shuttle_main,shuttle_units,*_ = shuttle_fixtures()
        fixtures = {'goz-g2t':(g2t_main,g2t_units),'goz-shuttle':(shuttle_main,shuttle_units)}
    for layout,name in (('goz-g2t','G2TDtcmProbe'),('goz-shuttle','ShuttleDTCMStartup')):
        flags = ('','--legacy-fpscr','--goz-g2t-legacy-fpscr') if layout=='goz-g2t' else ('','--legacy-fpscr')
        for profile in ('debug','release'):
            images = {}
            for flag in flags:
                out = WORK/layout/profile/(flag.removeprefix('--') or 'default')
                if compile_probes:
                    main,units = fixtures[layout]
                    unit_args = [value for unit in units for value in ('--unit',str(unit))]
                    argv = ['build',str(main),*unit_args,'--profile',profile,'--target',TARGET,
                            '--output',str(out),'--dtcm-layout',layout]
                    with redirect_stdout(StringIO()):
                        assert apc.main(argv+([flag] if flag else []))==0
                metadata = json.loads((out/'build-result.json').read_text(encoding='utf-8'))
                expected_bits = LEGACY_FPSCR_SET_BITS if flag else 0
                assert metadata.get('startupFPSCRSetBits',0)==expected_bits
                image = (out/(name+'.bin')).read_bytes()
                assert hashlib.sha256(image).hexdigest()==metadata['sha256']
                symbols = read_symbols(out/(name+'.symbols.txt'))
                stack,reset = struct.unpack_from('<II',image)
                for initial in SEEDS:
                    assert startup(image,reset,symbols['PASCALMAIN'],initial,stack=stack)==initial|expected_bits
                images[flag] = image
            assert len(images['--legacy-fpscr'])-len(images[''])==12
            if layout=='goz-g2t':
                assert images['--goz-g2t-legacy-fpscr']==images['--legacy-fpscr']
            print(layout,profile,len(flags)*len(SEEDS),'startup traces, Flash',
                  len(images['']),'->',len(images['--legacy-fpscr']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--archive-only',action='store_true')
    modes.add_argument('--reuse',action='store_true')
    args = parser.parse_args()
    archive()
    if not args.archive_only:
        compile_and_verify(compile_probes=not args.reuse)


if __name__=='__main__':
    main()
