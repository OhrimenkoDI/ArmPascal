"""Verify saved H743 USB reconnection captures offline. Never opens a device."""
import hashlib
import json
from pathlib import Path
import re
import struct
import sys


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def decode(raw, medium):
    """Check both independent statistics snapshots, including each logical unit."""
    if not __debug__:
        raise RuntimeError('Assertions required')
    words = struct.unpack('<216I',raw)
    assert words[:2] == (0x52454332,0) and medium in ('sd','nor')
    count, sector = (1,512) if medium == 'sd' else (2,4096)
    assert all(words[2:2+count]) and not any(words[2+count:8])
    sessions = []
    for pos in (8,112):
        duration, dcfg, dctl = words[pos:pos+3]
        stats = words[pos+3:pos+104]
        address = (dcfg >> 4) & 127
        assert address and dctl & 2 and duration >= 6000
        resets, _, configs, get_luns, commands, good, failed, reads, length, phase, class_reset = stats[:11]
        assert resets and configs and get_luns and good == commands and not (failed or phase)
        assert not any(stats[69:]) and not any(stats[55+7*count:69])
        luns = []
        for lun in range(count):
            start = 55+7*lun
            total, ok, errors, n, size, capacity, writes = stats[start:start+7]
            assert total == ok and not (errors or writes) and n and capacity
            assert size >= n*sector and size % sector == 0
            luns.append(dict(lun=lun,commands=total,reads=n,readBytes=size,
                             capacities=capacity,writeAttempts=writes))
        for key, expected in [('commands',commands),('reads',reads),('readBytes',length)]:
            assert sum(item[key] for item in luns) == expected
        sessions.append(dict(durationMs=duration,address=address,busResets=resets,configs=configs,
                             getMaxLun=get_luns,commands=commands,good=good,failed=failed,
                             phaseErrors=phase,classResets=class_reset,controlStalls=stats[14],
                             reads=reads,readBytes=length,luns=luns))
    return dict(blocks=words[2:2+count],blockBytes=sector,sessions=sessions)


def verify(path, *, timing=False):
    if not __debug__:
        raise RuntimeError('Assertions required')
    info = json.loads((path/'usb.json').read_bytes())
    assert info['profile'] in ('debug','release')
    image = path/'ram.bin'
    log = (path/'openocd.log').read_text(encoding='utf-8')
    assert log.count('CPUID=411fc271 DBGMCU=20036450 FLASHSIZE=2048 VECTOR=2001fffc RESET=08002e35') == 2
    assert 'Error:' not in log and 'pc: 0x24010034' in log
    assert digest(image) == digest(path/'readback.bin') == info['binSha256']
    assert digest(path/'openocd.log') == info['logSha256']
    assert image.stat().st_size % 4 == 0 and image.stat().st_size <= 0x50000
    assert f'SRAM_WORDS_OK={image.stat().st_size//4}\n' in log
    after = re.search(r'AFTER=([0-9a-fA-F]+) VTOR=08000000 CFSR=00000000 HFSR=00000000',log)
    assert after and not (int(after[1],16) & 0xa0000)
    assert log.count('CFSR=00000000 HFSR=00000000') == 2
    # Require two distinct intervals with USBSTOR, separated by a real absence.
    presence = ''.join('x' if rc else '+' if vid and service else '?' if vid else '-'
                       for _,rc,vid,service,_ in info['pnp'])
    assert re.search(r'\+{2,}\?*-{2,}\?*\+{2,}',presence), presence
    raw = (path/'result.bin').read_bytes()
    if timing:
        assert len(raw)==4064 and info['medium']=='sd'
        raw = raw[:864]
    data = decode(raw, info['medium'])
    data.update(capture=path.name,profile=info['profile'],medium=info['medium'],
                usbStor=presence,binSha256=digest(image),logSha256=info['logSha256'],
                resultSha256=digest(path/'result.bin'))
    return data


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit('Pass the directory of each saved USB reconnection capture.')
    print(json.dumps([verify(Path(p)) for p in sys.argv[1:]],indent=2))
