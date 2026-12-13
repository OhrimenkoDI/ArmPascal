"""Exercise the whole SCSI to storage path with both driver faults and MMIO."""
import json
from pathlib import Path
import check_weact_msc_storage as block
import check_weact_msc_mmio as mmio

ROOT = block.ROOT
WORK = ROOT/'build/weact-session'
PROBE = ROOT/'tests/fixtures/mini_h743_pascal/MSCSessionProbe.pp'


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    module = block.backend()
    rtl = block.ensure_compact_rtl(module, 'ARMV7EM', 'VFPV3_D16')
    files = [Path(__file__), Path(block.__file__), Path(mmio.__file__), PROBE, block.COMPILER,
             block.HAL/'weact_msc_session.pas', block.HAL/'weact_msc_session.inc', block.HAL/'weact_msc_scsi.pas',
             block.HAL/'weact_msc_storage.pas', block.HAL/'w25qxx_spi1.pas',
             block.QSPI/'w25qxx_qspi.pas', block.QSPI/'quadspi.pas']
    report = dict(hashes={p.relative_to(ROOT).as_posix(): block.sha(p) for p in files}, builds=[])
    for target in ('STM32H743VI', 'STM32H750VB'):
        for profile in ('debug', 'release'):
            out = WORK/target/profile
            cfg = dict(name='msc_probe', target=target, root=ROOT, source=PROBE, output=out,
                       compiler=block.COMPILER, rtl=rtl, fpu='VFPV3_D16', unitPaths=[block.HAL, block.QSPI])
            with module.project_lock(out):
                result = block.build(cfg, profile, module)
                record = block.verify(out)
                record['mmioOperations'] = mmio.verify(out, record['binSha256'])
            record.update(target=target, profile=profile, flashBytes=result['flashBytes'],
                          staticRamBytes=result['staticRamBytes'])
            print(record, flush=True)
            report['builds'].append(record)
    (WORK/'verified.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
