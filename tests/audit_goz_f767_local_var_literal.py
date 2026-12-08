"""Verify native SendStateB passing a local VAR literal and the full DTCM record."""

import hashlib
import json

from audit_goz_f767_udp_binary_payload import FLASH, SEND, expected_frame
from audit_goz_f767_uart2_rx_dma import BIN_SHA256, LISTING, REFERENCE, ROOT
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
                              UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


START, PACKET_CALL = 0x08001644, 0x08001664
MAINVAR = 0x2000F000
PAYLOAD = bytes((i*37+9) & 255 for i in range(240))


def trace(binary):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH,0x200000)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(FLASH,binary)
    cpu.mem_write(MAINVAR,PAYLOAD)
    cpu.reg_write(UC_ARM_REG_SP,0x2007FFF0)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
    captured = {}

    def observe(uc,pc,_size,_user):
        if pc==PACKET_CALL:
            head,address,length = (uc.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2))
            assert head==uc.reg_read(UC_ARM_REG_SP)+4
            data = bytes(uc.mem_read(head,4))
            assert (data,address,length)==(b'STB\0',MAINVAR,len(PAYLOAD))
            captured['localCall'] = {'headPointer':head,'temporary':data.hex(),'payloadPointer':address,'payloadBytes':length}
        elif pc==SEND:
            address,length = (uc.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1))
            frame = bytes(uc.mem_read(address,length))
            assert frame==expected_frame(PAYLOAD),frame.hex()
            assert bytes(uc.mem_read(MAINVAR,len(PAYLOAD)))==PAYLOAD
            captured['frame'] = {'address':address,'bytes':length,'crc':frame[-9:-1].decode('ascii'),'data':frame.hex()}
            uc.emu_stop()

    cpu.hook_add(UC_HOOK_CODE,observe)
    cpu.emu_start(START | 1,0,count=40000)
    assert 'localCall' in captured and 'frame' in captured,captured
    return captured


def main():
    binary = REFERENCE.read_bytes()
    assert hashlib.sha256(binary).hexdigest()==BIN_SHA256
    report = {'target':'STM32F767ZI','nativeBinSha256':BIN_SHA256,'listingSha256':hashlib.sha256(LISTING.read_bytes()).hexdigest(),
              'stopBeforeSend':True,'hardwareTested':False,**trace(binary)}
    (ROOT/'reports/goz-window-local-var-literal-native.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report['localCall'],report['frame']['bytes'],report['frame']['crc'])


if __name__=='__main__':
    main()
