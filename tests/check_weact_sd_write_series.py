"""Build and emulate guarded 1/8/32/128-sector H743 batches. No SWD access."""
import argparse
import json
from pathlib import Path
import struct

from check_weact_sd_compare import build, model, sd
from weact_sd_batch_model import check_batch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path, help='verified read capture for the selected SDHC')
    parser.add_argument('backup', type=Path, help='64 KiB blank gap before the FAT32 partition')
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('Assertions required')
    raw = args.capture.read_bytes()
    assert len(raw) == 1664 and raw[128:640] == raw[1152:]
    assert struct.unpack_from('<II', raw) == (0x53443034, 0)
    assert struct.unpack_from('<I', raw, 20)[0] == 30535680 and any(raw[40:56])
    cid = struct.unpack_from('<4I', raw, 40)
    data = args.backup.read_bytes()
    assert data in (bytes(65536), b'\xff'*65536)
    work = sd.ROOT/'build/weact-sd-write-series'
    work.mkdir(parents=True, exist_ok=True)
    with sd.backend().project_lock(work):
        for profile,opt in [('release','-O2'), ('debug','-O-')]:
            out = work/profile
            img, syms = build(out, cid, blank=data[0], series=True, opt=opt)
            reads = check_batch(img, syms)
            writes = check_batch(img, syms, writing=True)
            cases = {}
            for fault in ('identity', 'partition', 'occupied', 'verify', 'stop', ''):
                cases[fault or 'normal'] = model(img, syms, cid, data[0], fault, series=True)
            info = dict(sha256=sd.sha(out/'probe.bin'), bytes=len(img), readCases=reads,
                        writeCases=writes, writesInModel=cases, profile=profile,
                        driverSha256=sd.sha(sd.HAL/'weact_sdmmc1.pas'), compilerSha256=sd.sha(sd.FPC))
            (out/'verified.json').write_text(json.dumps(info, indent=2)+'\n', encoding='ascii')
            print(profile, info['sha256'], len(reads), len(writes), cases, flush=True)


if __name__ == '__main__':
    main()
