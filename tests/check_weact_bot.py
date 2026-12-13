"""Run the Pascal BOT packet engine and SCSI session on linked Cortex-M7 images.
Only initialization of the NOR chips and physical block I/O are modelled.
"""
import json
from pathlib import Path
import re
import struct
import check_weact_msc_storage as arm

WORK = arm.ROOT/'build/weact-bot'
FIX = arm.ROOT/'tests/fixtures/mini_h743_pascal'


def verify(out, flash_size, sd):
    image = (out/'bot.bin').read_bytes()
    listing = (out/'bot.symbols.txt').read_text()
    symbols = {k: int(v, 16) for v, k in re.findall(r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', listing, re.M)}
    assert ('W25Q' not in listing.upper()) == sd
    cpu = arm.Uc(arm.UC_ARCH_ARM, arm.UC_MODE_THUMB | arm.UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(arm.FLASH, flash_size)
    cpu.mem_map(arm.RAM, 0x80000)
    cpu.mem_write(arm.FLASH, image)
    start = symbols['_etext']-arm.FLASH
    cpu.mem_write(symbols['_data'], image[start:start+symbols['_edata']-symbols['_data']])
    cpu.reg_write(arm.UC_ARM_REG_XPSR, 1 << 24)
    calls = 0
    size = 512 if sd else 4096
    lun = 0 if sd else 1
    packet = symbols['BotPacket']
    stop = arm.RAM+0x70000
    events, addresses = [], set()
    fault = None
    batches = []
    original = bytes((n*31+21) & 255 for n in range(size))
    changed = bytes(x ^ 0xa5 for x in original)
    media = {7: original, 8: changed}

    def hook(machine, pc, width, op):
        a, b, ptr = (cpu.reg_read(reg) for reg in arm.REGS[:3])
        result = 0
        if op == 'W25Q_SPI_CAPACITY':
            result = 4 << 20
        elif op == 'W25QXX_INIT':
            cpu.mem_write(symbols['TC_$W25QXX_QSPI_$$_W25QXX_CAPACITY'], struct.pack('<I', 8 << 20))
        elif op == 'SDREADBLOCKS':
            n = cpu.reg_read(arm.REGS[3])+1
            assert sd and 2 <= n <= 8 and ptr%32==0
            assert arm.RAM <= ptr <= arm.RAM+0x80000-size*n
            assert b+n<=1024
            addresses.add(ptr)
            batches.append((b,n))
            result = 1
            for i in range(n):
                events.append((False,b+i))
                if fault == (False,b+i):
                    result = 0
                    break
                cpu.mem_write(ptr+i*size, media[b+i])
        elif op.startswith('MSC_'):
            assert a == lun and b in media and ptr % 32 == 0
            assert arm.RAM <= ptr <= arm.RAM+0x80000-size
            addresses.add(ptr)
            write = op == 'MSC_WRITEBLOCK'
            events.append((write, b))
            if fault == (write, b):
                result = 1
            elif write:
                media[b] = bytes(cpu.mem_read(ptr, size))
            else:
                cpu.mem_write(ptr, media[b])
        cpu.reg_write(arm.REGS[0], result)
        cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))

    for op in ['MSC_READBLOCK', 'MSC_WRITEBLOCK']+(['SDREADBLOCKS'] if sd else ['W25Q_SPI_INIT','W25Q_SPI_CAPACITY','W25QXX_INIT']):
        pc, = [v for k, v in symbols.items() if '_$$_'+op+'$' in k]
        cpu.hook_add(arm.UC_HOOK_CODE, hook, op, begin=pc, end=pc)

    def call(op, arg=0):
        nonlocal calls
        calls += 1
        cpu.reg_write(arm.REGS[0], op)
        cpu.reg_write(arm.REGS[1], arg)
        cpu.reg_write(arm.UC_ARM_REG_SP, arm.RAM+0x80000)
        cpu.reg_write(arm.UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(symbols['BotDispatch'] | 1, stop, count=50000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC) == stop
        assert cpu.reg_read(arm.UC_ARM_REG_SP) == arm.RAM+0x80000
        return cpu.reg_read(arm.REGS[0])

    def send(data, ok=True):
        cpu.mem_write(packet, data)
        assert call(1, len(data)) == ok

    tag = 0x80eaf2db

    def cbw(op, count=0, incoming=True, blocks=1, address=7, unit=lun):
        cmd = bytearray(16)
        cmd[0] = op
        if op in (0x28, 0x2a):
            struct.pack_into('>I', cmd, 2, address)
            struct.pack_into('>H', cmd, 7, blocks)
        if op in (3, 0x12):
            cmd[4] = 18 if op == 3 else 36
        return struct.pack('<4sIIBBB', b'USBC', tag, count, 128 if incoming else 0,
                           unit, 6 if op in (0, 3, 0x12) else 10)+cmd

    def state(phase, halt=0):
        expected = phase | halt << 8 | int(not halt and phase in (0, 2)) << 16
        actual = call(4)
        assert actual == expected, (hex(actual), hex(expected), calls)

    def receive(length):
        assert call(2) == length
        data = bytes(cpu.mem_read(packet, length))
        assert call(2) == length and data == cpu.mem_read(packet, length)
        assert call(3) and not call(3)
        return data

    def release():
        state(4, 3)
        call(6, 1)
        state(4, 3)
        send(cbw(0), False)
        assert not call(2)
        call(5)
        state(0, 3)
        call(6, 1)
        state(0, 2)
        call(6, 2)
        state(0)

    def csw(code=0, residue=0, halt=0):
        state(3, halt)
        if halt == 1:
            assert not call(2)
            call(6, 1)
        assert receive(13) == struct.pack('<4sIIB', b'USBS', tag, residue, code)
        if code == 2:
            release()
        else:
            if halt == 2:
                state(0, 2)
                call(6, 2)
            state(0)

    def read(data):
        for i in range(0, len(data), 64):
            assert receive(64) == data[i:i+64]

    def write(data):
        for i in range(0, len(data), 64):
            send(data[i:i+64])

    assert call(0, 1) == 0 and call(8) == lun
    # USB-IF BOT 1.0, table 6.1, cases 1 to 13.
    for incoming in (False, True):
        for op in [0, 0x28, 0x2a]:
            send(cbw(op, 0, incoming))
            csw(2 if op else 0)
    send(cbw(0, 25))
    csw(0, 25, 1)
    assert not events
    send(cbw(0x28, 0xffffffff))
    read(original)
    csw(0, 0xffffffff-size, 1)
    send(cbw(0x28, size*2, blocks=2))
    read(original+changed)
    csw()
    assert events == [(False, 7), (False, 7), (False, 8)]
    events.clear()
    send(cbw(0x28, size-1))
    csw(2, size-1, 1)
    send(cbw(0x2a, size))
    csw(2, size, 1)
    send(cbw(0, 24, False))
    csw(0, 24, 2)
    send(cbw(0x28, size, False))
    csw(2, size, 2)
    assert not events
    send(cbw(0x2a, size+64, False))
    write(changed)
    send(original[:64], False)
    csw(0, 64, 2)
    assert media[7] == changed
    send(cbw(0x2a, size*2, False, 2))
    write(original+original)
    csw()
    assert media[7] == media[8] == original
    assert events == [(True, 7), (True, 7), (True, 8)]
    events.clear()
    send(cbw(0x2a, size-1, False))
    csw(2, size-1, 2)
    # Invalid CBWs cannot be recovered just by clearing halt.
    bad = [b'', bytes(30), cbw(0)+b'x', bytes(64)]
    for index, value in [(0, 0), (3, 0x53), (12, 1), (13, lun+1), (13, 16), (14, 0), (14, 17), (14, 33)]:
        raw = bytearray(cbw(0))
        raw[index] = value
        bad.append(bytes(raw))
    for raw in bad:
        send(raw)
        release()
    for partial in (b'', b'x', bytes(63)):
        send(cbw(0x2a, size, False))
        write(changed[:-64])
        send(partial)
        csw(2, size, 2)
    send(cbw(0x2a, size, False))
    write(changed[:-64])
    call(5)
    state(0)
    assert not events and media[7] == original
    # Windows issues 12-byte REQUEST SENSE after unsupported VPD queries.
    padded = bytearray(cbw(3,18))
    padded[14] = 12
    padded[26] = 1
    send(bytes(padded))
    csw(1,18,1)
    padded[26] = 0
    send(bytes(padded))
    data = receive(18)
    assert (data[2],data[12]) == (5,0x24)
    csw()
    # Write protection and sense persist until a delivered response.
    assert not call(0)
    send(cbw(0x2a, size, False))
    csw(1, size, 2)
    send(cbw(3, 18))
    assert call(2) == 18
    call(5)
    assert not call(3)
    for sense in ((7, 0x27), (0, 0)):
        send(cbw(3, 18))
        data = receive(18)
        assert (data[2], data[12]) == sense
        csw()
    assert not events and not call(0, 1)
    send(cbw(0x12, 36))
    assert receive(36)[8:13] == b'WeAct'
    csw()
    send(cbw(0x25, 8))
    assert receive(8) == struct.pack('>II', 1023 if sd else 2047, size)
    csw()
    for writable in (0, 1):
        assert not call(0, writable)
        wp = 0 if writable else 128
        for op, header in [(0x23, struct.pack('>IIBBH', 8, 1024 if sd else 2048, 2, 0, size)),
                           (0x1a, bytes([3,0,wp,0])), (0x5a, bytes([0,6,0,wp,0,0,0,0]))]:
            for n in (1, len(header), 255):
                raw = bytearray(cbw(op,n))
                raw[14] = 6 if op == 0x1a else 10
                if op != 0x23:
                    raw[17] = 0
                raw[19 if op == 0x1a else 23] = n
                send(bytes(raw))
                assert receive(min(n,len(header))) == header[:n]
                csw(0, max(0,n-len(header)), int(n>len(header)))
            raw[16] = 1
            send(bytes(raw))
            csw(1,n,1)
        cache = bytes([8,18,1])+bytes(17)
        exceptions = bytes([28,10,8])+bytes(9)
        for page, content in [(8,cache),(28,exceptions),(63,cache+exceptions)]:
            for op in (0x1a,0x5a):
                n = len(content)
                head = bytes([n+3,0,wp,0]) if op == 0x1a else bytes([0,n+6,0,wp,0,0,0,0])
                raw = bytearray(cbw(op,64))
                raw[14] = 6 if op == 0x1a else 10
                raw[17] = page
                raw[19 if op == 0x1a else 23] = 64
                send(bytes(raw))
                assert receive(n+len(head)) == head+content
                csw(0,64-n-len(head),1)
    if sd:
        assert batches==[(7,2)]
        for lba in [*range(9,24),1022,1023]:
            media[lba] = struct.pack('<I',lba)*128
        # The last sector in a partial batch must never escape the READ(10).
        for start,n,groups in [(7,17,[(7,8),(15,8)]),(7,10,[(7,8),(15,2)]),
                               (1022,2,[(1022,2)])]:
            batches.clear()
            events.clear()
            send(cbw(0x28,n*size,blocks=n,address=start))
            read(b''.join(media[i] for i in range(start,start+n)))
            csw()
            assert batches==groups and events==[(False,i) for i in range(start,start+n)]
        batches.clear()
        events.clear()
        send(cbw(0x28,2*size,blocks=2,address=1023))
        csw(1,2*size,1)
        send(cbw(0x28,8*size-1,blocks=8))
        csw(2,8*size-1,1)
        assert not batches and not events
        # Reset after a partial ACK, with another packet pending. Change
        # the same LBAs so a stale buffer cannot look like fresh data.
        for reset in (5,0):
            send(cbw(0x28,8*size,blocks=8))
            assert receive(64)==media[7][:64] and call(7)==8*size-64
            assert call(2)==64
            call(reset,1)
            assert not call(3) and not call(2)
            state(0)
            media[7] = bytes(x^255 for x in media[7])
            send(cbw(0x28,8*size,blocks=8))
            read(b''.join(media[i] for i in range(7,15)))
            csw()
        assert batches==[(7,8)]*4 and media[7]==original
        # A partial DMA failure on batch two must not expose any of it.
        fault = (False,16)
        send(cbw(0x28,10*size,blocks=10))
        read(b''.join(media[i] for i in range(7,15)))
        assert call(7)==2*size and not call(2)
        csw(1,2*size,1)
        assert batches[-2:]==[(7,8),(15,2)]
        send(cbw(3,18))
        data = receive(18)
        assert (data[2],data[12])==(3,0x11)
        csw()
    for writing in [False, True]:
        fault = (writing, 8)
        send(cbw(0x2a if writing else 0x28, size*2, not writing, 2))
        if writing:
            write(changed+changed)
            assert media[7] == changed and media[8] == original
        else:
            if not sd:
                read(original)
            assert not call(2)
        csw(1, 2*size if sd and not writing else size, 2 if writing else 1)
        send(cbw(3, 18))
        data = receive(18)
        assert (data[2], data[12]) == (3, 3 if writing else 0x11)
        csw()
    assert len(addresses) == 1
    return dict(calls=calls, cases=13, invalid=len(bad), buffer=hex(addresses.pop()))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = arm.backend()
    rtl = arm.ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    results = []
    for name in ['BotSD', 'BotNOR']:
        for target, flash in [('STM32H743VI', 0x200000), ('STM32H750VB', 0x20000)]:
            for profile in ('debug', 'release'):
                out = WORK/name/target/profile
                cfg = dict(name='bot', target=target, root=arm.ROOT, source=FIX/(name+'.pp'), output=out,
                           compiler=arm.COMPILER, rtl=rtl, fpu='VFPV3_D16', unitPaths=[arm.HAL, arm.QSPI])
                with module.project_lock(out):
                    result = arm.build(cfg, profile, module)
                    row = verify(out, flash, name == 'BotSD')
                    row.update(target=target, profile=profile, probe=name, flashBytes=result['flashBytes'],
                               staticRamBytes=result['staticRamBytes'], binSha256=arm.sha(out/'bot.bin'),
                               disassemblySha256=arm.sha(out/'bot.disasm.txt'))
                    results.append(row)
                print(name, target, profile, row['calls'], row['buffer'])
    (WORK/'verified.json').write_bytes((json.dumps(results, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
