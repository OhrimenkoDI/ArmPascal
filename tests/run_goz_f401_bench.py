"""Opt-in, monitor-only GozStend sensor test. This runner does not write Flash."""

import argparse
from datetime import datetime, timezone
import json
import math
import re
from unittest.mock import patch

import f401_flash_runner as cube
import f401_ram_runner as ram
import run_dma_config as config
import run_goz_f401_full as full
from run_goz_f401_soft_i2c import SNAPSHOT


WORK = full.ROOT/'build/goz-f401-bench'
NAME = 'GozF401SensorProbe'
SAMPLES = 8
COUNT = 2+SAMPLES*4
MARKER = 0xAD345806


def build():
    source = config.write(WORK/'probe'/f'{NAME}.mpas', f'''program {NAME};
uses uADXL345Soft;
var Results: array[0..{COUNT-1}] of DWord;
    Sample, Op, Pacing, Slot: Word;
begin
  Results[0]:=$F4010001;
  ADXL34SottInit();
  for Op:=1 to 480 do begin
    ADXL34Realtime();
    for Pacing:=1 to 25 do nop;
  end;
  for Sample:=0 to {SAMPLES-1} do begin
    Delay_ms(25);
    for Op:=1 to 256 do begin
      ADXL34Realtime();
      for Pacing:=1 to 25 do nop;
    end;
    Slot:=1+Sample*4;
    Results[Slot]:=LongWord(LongInt(AccX));
    Results[Slot+1]:=LongWord(LongInt(AccY));
    Results[Slot+2]:=LongWord(LongInt(AccZ));
    Results[Slot+3]:=LongWord(LongInt(AccVib));
  end;
  Results[{COUNT-1}]:=${MARKER:08X};
  while true do;
end.
''')
    out = WORK/'ram'
    units = [SNAPSHOT/name for name in ('uADXL345Soft.mpas', 'uUSART1DMA2p401.mpas')]
    image, symbols, _ = ram.build(source, units, out, 'release', libraries=full.LIBRARIES,
                                 target_name=full.TARGET.name)
    return image, symbols


def signed(value):
    return value-(1 << 32) if value & (1 << 31) else value


def restore(work):
    cube.call(work, 'restore-native-boot', '-rst', '-run')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe-serial', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9A-Fa-f]{24}', args.probe_serial):
        parser.error('ST-Link serial must contain 24 hexadecimal digits')
    run = WORK/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')/'sensor'
    image, symbols = build()
    results = symbols[f'U_$P${NAME.upper()}_$$_RESULTS']
    with patch.object(ram, 'SERIAL', args.probe_serial), patch.object(cube, 'SERIAL', args.probe_serial):
        try:
            data, metadata = ram.run(image, symbols, results, COUNT, run, flash_check=True, run_ms=1000)
        finally:
            restore(run)
    assert data[0] == 0xF4010001 and data[-1] == MARKER, data
    samples = [list(map(signed, data[offset:offset+4])) for offset in range(1, COUNT-1, 4)]
    norms = [round(math.hypot(*row[:3]), 2) for row in samples]
    assert all(128 < norm < 384 for norm in norms), samples
    assert len({tuple(row[:3]) for row in samples}) > 1, samples
    report = {'status': 'passed', 'samplesXYZVibration': samples, 'normLSB': norms,
              'logs': run.relative_to(full.ROOT).as_posix(), **metadata}
    path = full.ROOT/'reports/goz-f401-bench-sensor.json'
    path.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
