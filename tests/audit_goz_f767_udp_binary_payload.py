"""Run the stock F767 binary frame builder up to its send call in Unicorn."""

import hashlib
import json
import zlib

from audit_goz_f767_uart2_rx_dma import BIN_SHA256, FLASH, LISTING, REFERENCE, ROOT
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
                              UC_ARM_REG_XPSR, UC_CPU_ARM_CORTEX_M7)


ENTRY, SEND = 0x08000278, 0x080003B6
PAYLOAD_READ, PAYLOAD_WRITE = 0x080002DC, 0x080002DE
HEAD, SOURCE, DESTINATION = 0x20008000, 0x20008100, 0x2000A98C
PAYLOAD = bytes.fromhex('9100a4ff03')


def expected_frame(payload):
    body = b'STB'+payload+b'*'
    return b'@'+body+f'{zlib.crc32(body):08X}'.encode('ascii')+b'\r'


def trace(binary,payload):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(FLASH,0x200000)
    cpu.mem_map(0x20000000,0x80000)
    cpu.mem_write(FLASH,binary)
    cpu.mem_write(HEAD,b'STB\0')
    cpu.mem_write(SOURCE,payload+b'\xa5')
    cpu.reg_write(UC_ARM_REG_R0,HEAD)
    cpu.reg_write(UC_ARM_REG_R1,SOURCE)
    cpu.reg_write(UC_ARM_REG_R2,len(payload))
    cpu.reg_write(UC_ARM_REG_SP,0x2007FFF0)
    cpu.reg_write(UC_ARM_REG_XPSR,1 << 24)
    report,transfers,current = {},[],[0]

    def code(uc,pc,_size,_user):
        current[0] = pc
        if pc==SEND:
            address,length = (uc.reg_read(reg) for reg in (UC_ARM_REG_R0,UC_ARM_REG_R1))
            assert address==DESTINATION,(hex(address),length)
            frame = bytes(uc.mem_read(address,length))
            assert frame==expected_frame(payload),frame.hex()
            report.update({'bytes':length,'frame':frame.hex()})
            uc.emu_stop()

    def memory(uc,kind,address,width,value,_user):
        if current[0] in (PAYLOAD_READ,PAYLOAD_WRITE):
            reading = kind==UC_MEM_READ
            data = int.from_bytes(uc.mem_read(address,width),'little') if reading else value
            transfers.append(('read' if reading else 'write',address,width,data))

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(ENTRY | 1,0,count=20000)
    expected = [transfer for i,value in enumerate(payload)
                for transfer in (('read',SOURCE+i,1,value),('write',DESTINATION+4+i,1,value))]
    assert transfers==expected and report,(transfers,report)
    return {**report,'payloadTransfers':transfers}


def main():
    binary = REFERENCE.read_bytes()
    assert hashlib.sha256(binary).hexdigest()==BIN_SHA256
    report = {'target':'STM32F767ZI','nativeBinSha256':BIN_SHA256,'listingSha256':hashlib.sha256(LISTING.read_bytes()).hexdigest(),
              'stopBeforeSend':True,'hardwareTested':False,'empty':trace(binary,b''),'nonempty':trace(binary,PAYLOAD)}
    (ROOT/'reports/goz-window-udp-binary-payload-native.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report['nonempty']['frame'])


if __name__=='__main__':
    main()
