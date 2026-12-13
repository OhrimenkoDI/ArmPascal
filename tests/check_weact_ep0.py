"""Replay WeAct FS SETUPs in Cortex-M7 code. Run check_weact_usb_reconnect.py first."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

from check_weact_usb_capture import verify as verify_capture
from check_weact_nor_usb_ram import arm, machine, BASE, ROOT
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ

WORK = ROOT/'build/weact-ep0'
USB = 0x40080000
IN, OUT, FIFO = USB+0x900, USB+0xb00, USB+0x1000
STALL, ENABLE, PACKET = 1 << 21, 1 << 31, 1 << 19
SETUP_SIZE = (3 << 29) | PACKET | 24
DEVICE = bytes.fromhex('12 01 00 02 00 00 00 40 83 04 2a 57 00 02 01 02 03 01')
CONFIG = bytes.fromhex('09 02 20 00 01 01 00 80 32 09 04 00 00 02 08 06 50 00 '
                       '07 05 81 02 40 00 00 07 05 01 02 40 00 00')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def string_descriptor(text):
    data = text.encode('utf-16-le')
    return bytes([len(data)+2, 3])+data


def exercise(binary, symbols, medium, address):
    cpu = machine(binary, symbols, BASE)
    cpu.mem_map(USB, 0x2000)
    rx, tx, trace, writes = [], bytearray(), [], []

    def symbol(name):
        pc, = [v for k, v in symbols.items() if k.split('_$$_')[-1].split('$')[0] == name]
        return pc

    def put(addr, value):
        cpu.mem_write(addr, struct.pack('<I', value))

    def word(addr):
        return int.from_bytes(cpu.mem_read(addr, 4), 'little')

    def io(uc, access, addr, size, value, _):
        assert size == 4 and addr % 4 == 0
        if access == UC_MEM_READ:
            if addr == USB+0x10:  # Flush completed.
                put(addr, 0)
            elif addr == USB+0x14:
                put(addr, (0x10 if rx else 0) | irq)
            elif addr == FIFO:
                put(addr, rx.pop(0))
        else:
            writes.append((addr, value))
            if addr == FIFO:
                tx.extend(struct.pack('<I', value))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, io, begin=USB, end=FIFO+3)

    def skip_init(uc, pc, width, _):
        # Clock/GPIO setup is outside the EP0 model. No other function is replaced.
        uc.reg_write(arm.REGS[0], 0)
        uc.reg_write(arm.UC_ARM_REG_PC, uc.reg_read(arm.UC_ARM_REG_LR))

    init = symbol('USB_INIT')
    cpu.hook_add(arm.UC_HOOK_CODE, skip_init, begin=init, end=init)

    def call(name):
        stop = 0x24070000
        cpu.reg_write(arm.UC_ARM_REG_SP, 0x24080000)
        cpu.reg_write(arm.UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(symbol(name) | 1, stop, count=200000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC) == stop
        assert cpu.reg_read(arm.UC_ARM_REG_SP) == 0x24080000

    def poll(in_event=0, out_event=0):
        # Each call injects a new event snapshot, including write-one-to-clear flags.
        for endpoint, flags in ((IN, in_event), (OUT, out_event)):
            put(endpoint+8, flags)
            put(endpoint+0x28, 0)
        writes.clear()
        call('USB_POLL')
        assert not rx
        for endpoint, flags in ((IN, in_event), (OUT, out_event)):
            if flags:
                assert (endpoint+8, flags) in writes

    stats = symbol('MSCUSBSTATS')
    irq = 0
    call('MSCUSBSTART')
    irq = 1 << 12
    poll()
    irq = 0
    assert word(USB+0x800) == 3 and word(OUT+16) == SETUP_SIZE
    put(IN+0x18, 64)  # available FIFO words

    def setup(req, value, length, expected, index=0, *, split=False):
        packet = struct.pack('<BBHHH', req >> 8, req & 255, value, index, length)
        before = word(stats+14*4)
        number = len(trace)+1
        tx.clear()
        put(USB+0x20, (6 << 17) | (8 << 4))
        rx.extend(struct.unpack('<II', packet))
        if split:
            poll()
            assert word(stats+4) == number-1 and not tx
        poll(out_event=8)
        code = (req << 16) | value
        assert word(stats+4) == number and word(stats+11*4) == code
        if number <= 8:
            assert word(stats+(47+number-1)*4) == code
        stalled = expected is None
        assert word(stats+14*4) == before + int(stalled)
        for ep in (IN, OUT):
            assert bool(word(ep) & STALL) == stalled
        if stalled:
            assert not tx and not word(IN) & ENABLE
            assert not any(a == IN+16 for a, _ in writes)
            assert (OUT+16, SETUP_SIZE) in writes
        else:
            assert word(IN) & ENABLE
            assert (IN+16, PACKET | len(expected)) in writes
            assert tx == expected + bytes(-len(expected) % 4), (packet.hex(), tx, expected)
            put(IN, word(IN) & ~ENABLE)
            poll(in_event=1)
            if length:
                assert word(OUT) & ENABLE
                put(OUT, word(OUT) & ~ENABLE)
                poll(out_event=1)
            assert word(OUT+16) == SETUP_SIZE
        trace.append(dict(code=hex(code), setup=packet.hex(), result='STALL' if stalled else len(expected)))

    # Reconstruct the four logged bytes. wIndex and wLength are model inputs.
    dual = medium == 'nor'
    serial = ('06' if dual else '04')+'CA'+f'{0x12345678 ^ 0xdeadbeef:08X}'
    product = 'ArmPascal Dual NOR' if dual else 'ArmPascal SDHC'
    setup(0x8006, 0x0100, 8, DEVICE[:8])
    setup(5, address, 0, b'')
    setup(0x8006, 0x0100, 18, DEVICE)
    setup(0x8006, 0x0200, 9, CONFIG[:9])
    setup(0x8006, 0x0303, 255, string_descriptor(serial), 0x409)
    setup(0x8006, 0x0300, 255, bytes.fromhex('04 03 09 04'))
    setup(0x8006, 0x0302, 255, string_descriptor(product), 0x409)
    setup(0x8006, 0x0600, 10, None)
    # No bus reset or CLEAR_FEATURE between the protocol stall and the next SETUP.
    setup(0x8006, 0x0200, 255, CONFIG, split=True)
    setup(9, 1, 0, b'')
    setup(0xa1fe, 0, 1, bytes([dual]))
    assert word(stats+14*4) == 1
    bulk = (word(IN+32), word(OUT+32))
    assert all(v & 0x8000 and not v & STALL for v in bulk)
    # Synthetic negative controls and repeated requests while configured.
    setup(0x8006, 0x0600, 10, None, split=True)
    setup(0x8006, 0x0600, 10, None)
    setup(0x8008, 0, 1, b'\x01')
    setup(0x8006, 0x0700, 9, None)
    setup(0x8006, 0x0100, 64, DEVICE)
    setup(0x8006, 0x03ff, 255, None)
    setup(0xa1fe, 0, 1, bytes([dual]))
    assert word(USB+0x800) == (address << 4) | 3
    assert (word(IN+32), word(OUT+32)) == bulk
    assert [word(stats+4*i) for i in (0, 2, 3, 4, 9, 10, 14)] == [1, 1, 2, 0, 0, 0, 5]
    return trace


def archived_prefixes(capture, timing):
    path = ROOT/'build/h743ether-20261213'/capture['capture']
    checked = verify_capture(path, timing=timing)
    for field in ('binSha256', 'resultSha256', 'logSha256', 'profile', 'medium'):
        assert checked[field] == capture[field]
    words = struct.unpack_from('<216I', (path/'result.bin').read_bytes())
    prefixes = []
    for index, pos in enumerate((8, 112)):
        for name, value in checked['sessions'][index].items():
            assert capture['sessions'][index][name] == value, (path, name)
        stats = words[pos+3:pos+104]
        assert stats[1] >= 8 and stats[14] == 1
        prefixes.append([hex(code) for code in stats[47:55]])
    return prefixes


def check_image(folder, image_hash, captures, require_archive):
    binary = (folder/'probe.bin').read_bytes()
    sha = hashlib.sha256(binary).hexdigest()
    assert image_hash == sha
    listing = (folder/'probe.symbols.txt').read_text()
    symbols = {k:int(v, 16) for v, k in re.findall(r'^([0-9a-f]{8}) [TtDdBb] (\S+)$', listing, re.M)}
    assert symbols['ProbeEntry'] == BASE
    sessions = []
    for capture in captures:
        medium = capture['medium']
        match = sha == capture['binSha256']
        if require_archive:
            assert match, (folder, sha, capture['binSha256'])
            prefixes = archived_prefixes(capture, timing='group' in capture)
        assert len(capture['sessions']) == 2
        for index, session in enumerate(capture['sessions']):
            assert session['controlStalls'] == session['configs'] == session['getMaxLun'] == 1
            assert session['commands'] == session['good'] > 0 and not session['phaseErrors']
            trace = exercise(binary, symbols, medium, session['address'])
            prefix = [row['code'] for row in trace[:8]]
            if 'firstSetup' in session:
                assert prefix == session['firstSetup']
            if require_archive:
                assert prefix == prefixes[index]
            sessions.append(dict(capture=capture['capture'], captureHashMatch=match,
                                 address=session['address'], historicalGood=session['good'],
                                 rawPrefix=prefix if require_archive else None,
                                 modeledRequests=len(trace),
                                 modeledStalls=sum(row['result'] == 'STALL' for row in trace)))
    assert sessions
    return dict(binSha256=sha, sessions=sessions, bytes=len(binary),
                symbols={n:hex(v) for n,v in symbols.items() if n.split('_$$_')[-1].split('$')[0]
                         in ('USB_POLL','SETUP','STALL','USB_STALLCONTROL')}), trace


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', action='store_true',
                        help='Also verify 2026-12-13 raw captures, exact hashes and FIFO probes')
    args = parser.parse_args()
    manifest = ROOT/'build/weact-usb-reconnect/verified.json'
    if not manifest.exists():
        parser.error('Build the four images first: python tests/check_weact_usb_reconnect.py')
    verified = json.loads(manifest.read_bytes())
    report = dict(scope='Cortex-M7 model with synthetic SETUP lengths, indices and post-prefix requests',
                  archive=args.archive, inputs={}, images={})
    inputs = [Path(__file__).resolve(), ROOT/'tests/check_weact_usb_capture.py',
              ROOT/'tests/check_weact_nor_usb_ram.py', arm.HAL/'weact_msc_usb.inc',
              arm.HAL/'stm32h7_usb_fs.pas']
    if args.archive:
        fifo = ROOT/'build/weact-usb-fifo'
        source = ROOT/'reports/weact-usb-fifo-20261213.json'
        inputs.extend([source, fifo/'hal/stm32h7_usb_fs.pas', fifo/'hal/weact_msc_usb.inc'])
        history = json.loads(source.read_bytes())
        assert digest(arm.HAL/'weact_msc_usb.inc') == history['sources']['inputs']['weact_msc_usb.inc']
        assert digest(inputs[-2]) == history['sources']['patched']
        assert digest(inputs[-1]) == history['sources']['inputs']['weact_msc_usb.inc']
    for medium, name in [('sd', 'sd-bot-batch'), ('nor', 'quadspi-fifo')]:
        source = ROOT/f'reports/weact-{name}-20261213.json'
        inputs.append(source)
        captures = json.loads(source.read_bytes())['usb']
        for profile in ('debug', 'release'):
            key = medium+'-'+profile
            capture, = [c for c in captures if c['medium'] == medium and c['profile'] == profile]
            path = ROOT/f'build/weact-{medium}-usb-reconnect'/profile
            row, trace = check_image(path, verified[key]['binSha256'], [capture], args.archive)
            report['images'][key] = row
            print(key, len(row['sessions']), 'sessions, capture hash match:', row['sessions'][0]['captureHashMatch'])
            if args.archive:
                dual = medium == 'nor'
                path = fifo/'nor-reconnect'/profile if dual else fifo/(profile+'8')
                runs = [c for c in history['norHardware' if dual else 'hardware'] if c['profile'] == profile]
                assert len(runs) == (1 if dual else 2) and all(c['medium'] == medium for c in runs)
                row, trace = check_image(path, runs[0]['binSha256'], runs, True)
                report['images']['fifo-'+key] = row
                print('fifo-'+key, len(row['sessions']), 'sessions, capture hash match: True')
            if key == 'sd-debug':
                report['exampleTrace'] = trace
    sessions = [s for row in report['images'].values() for s in row['sessions']]
    report['totals'] = dict(images=len(report['images']), sessions=len(sessions),
                            historicalGood=sum(s['historicalGood'] for s in sessions),
                            modeledRequests=sum(s['modeledRequests'] for s in sessions),
                            modeledStalls=sum(s['modeledStalls'] for s in sessions))
    print(report['totals'])
    report['inputs'] = {p.relative_to(ROOT).as_posix():digest(p) for p in inputs}
    WORK.mkdir(parents=True, exist_ok=True)
    target = WORK/('archive.json' if args.archive else 'verified.json')
    target.write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
