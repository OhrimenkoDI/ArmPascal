"""Check native forwarding of ^string[1] through GOZ-Window's UDP wrapper."""

import hashlib
import json
import struct

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, FLASH, LISTING, REFERENCE, ROOT
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
                              UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


ENTRY, UDP_CALL = 0x080018E4, 0x0800199C
COPY_CALL, COPY_RETURN = 0x08000704, 0x08000708
SOURCE = 0x20008000
VALUE = b'\x91\x00\xa4\xff\x03'
RAW_COUNT = 0x00010005


def trace(binary):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH,0x200000)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(FLASH,binary)
    cpu.mem_write(0x20000000,b'\xa5'*0x80000)
    cpu.mem_write(SOURCE,VALUE)
    cpu.reg_write(UC_ARM_REG_R0,SOURCE)
    cpu.reg_write(UC_ARM_REG_R1,RAW_COUNT)
    cpu.reg_write(UC_ARM_REG_SP,0x2007FFF0)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
    expected = {}

    def observe(uc,pc,_size,_user):
        if pc==UDP_CALL:
            stack = uc.reg_read(UC_ARM_REG_SP)
            pointer,count = struct.unpack('<II',uc.mem_read(stack,8))
            expected['udpArguments'] = {'pointer':pointer,'countWordOnStack':count}
        elif pc==COPY_CALL:
            destination,pointer,count = (uc.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2))
            expected['copyArguments'] = {'destination':destination,'pointer':pointer,'count':count}
        elif pc==COPY_RETURN:
            destination = expected['copyArguments']['destination']
            expected['copiedBytes'] = bytes(uc.mem_read(destination,len(VALUE))).hex()
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE,observe)
    cpu.emu_start(ENTRY | 1,0,count=20000)
    assert expected['udpArguments']=={'pointer':SOURCE,'countWordOnStack':RAW_COUNT},expected
    assert expected['copyArguments']['pointer']==SOURCE and expected['copyArguments']['count']==len(VALUE),expected
    assert expected['copiedBytes']==VALUE.hex(),expected
    return expected


def main():
    binary = REFERENCE.read_bytes()
    assert hashlib.sha256(binary).hexdigest()==BIN_SHA256
    report = {'target':'STM32F767ZI','nativeBinSha256':BIN_SHA256,'listingSha256':hashlib.sha256(LISTING.read_bytes()).hexdigest(),
              'entry':ENTRY,'udpCall':UDP_CALL,'copyCall':COPY_CALL,'stopBeforeEtherSend':True,
              'hardwareTested':False,**trace(binary)}
    (ROOT/'reports/goz-window-udp-string-pointer-native.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
