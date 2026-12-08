"""Execute the unmodified GOZ-Window timer module from SRAM on NUCLEO-F767ZI."""
from datetime import datetime, timezone
import json

import apc
from run_goz_window_systick import INPUT, INPUT_SHA, TIMING, TIMING_SHA, mainvar_fixture, write
from run_hardware_f767_mainvar import build, ping, read_flash, reference_flash
from run_hardware_f767_ram_fpu import RAM, SERIAL, run, sha


ROOT = apc.ROOT
WORK = ROOT / 'build/goz-window-systick-hardware'
MARKER = 0x600D008D
EXPECTED = (0xFFFFFF, 7, 0xFFFFFFFF, 0, 0, 0x80000000, 0x80000000, 0x80000000,
            1, 2, 159999, MARKER)
SOURCE = """program SysTickHardwareProbe;
uses uTiming, uMainVar;
var Results: array[0..11] of DWord;
    Control, Ticked: DWord;
begin
  Set_System_Tick();
  Results[0] := STK_LOAD;
  Control := STK_CTRL;
  Results[1] := Control and 7;

  InitMainTimer();
  Results[2] := MainVar.MinDelay;
  Results[3] := MainVar.MaxDelay;

  STK_CTRL := 0;
  SetTimer();
  Results[4] := STK_VAL;
  HiTimer := 0x80;
  GetTimer();
  Results[5] := dtimer;
  Results[6] := MainVar.MinDelay;
  Results[7] := MainVar.MaxDelay;
  if (MainVar.MidDelay > 21474.0) and (MainVar.MidDelay < 21475.0) then
    Results[8] := 1;

  STK_LOAD := 159999;
  SetTimer();
  STK_CTRL := 7;
  repeat Ticked := STK_CTRL.COUNTFLAG; until Ticked = 1;
  repeat Ticked := STK_CTRL.COUNTFLAG; until Ticked = 1;
  STK_CTRL := 0;
  Results[9] := HiTimer;
  Results[10] := STK_LOAD;
  Results[11] := 0x600D008D;
  while true do;
end.
"""


def main():
    assert sha(INPUT) == INPUT_SHA and sha(TIMING) == TIMING_SHA
    source = write(WORK / 'input/SysTickHardwareProbe.mpas', SOURCE)
    mainvar = mainvar_fixture(WORK / 'input/uMainVar.mpas')
    images = [build(source, [mainvar, TIMING], profile, len(EXPECTED),
                    output_root=WORK, libraries=['systick-f767'])
              for profile in ('release', 'debug')]

    original_hash, board_ip = reference_flash()
    folder = WORK / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True)
    read_flash(folder, 'flash-before', original_hash)
    before_ping = ping(folder, 'ping-before', board_ip)
    device = run(images, folder, expected=EXPECTED)
    read_flash(folder, 'flash-after', original_hash)
    after_ping = ping(folder, 'ping-after', board_ip)
    assert sha(INPUT) == INPUT_SHA and sha(TIMING) == TIMING_SHA
    report = {'status': 'passed', 'board': 'NUCLEO-F767ZI', 'probeSerial': SERIAL,
              'deviceRegister': device, 'flashSha256BeforeAndAfter': original_hash,
              'codeAddress': RAM.flash_base, 'ramDataAddress': RAM.ram_base,
              'fpu': 'VFPV3_D16', 'isrCountPerProfile': 2,
              'checksPerProfile': len(EXPECTED)-1, 'sourceSha256': sha(source),
              'timingSourceSha256': TIMING_SHA, 'mainVarSourceSha256': INPUT_SHA,
              'mainVarFixtureSha256': sha(mainvar),
              'pingRepliesBefore': before_ping, 'pingRepliesAfter': after_ping,
              'logs': folder.relative_to(ROOT).as_posix(), 'images': images}
    (ROOT / 'reports/goz-window-systick-hardware.json').write_text(
        json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(f'{len(EXPECTED)-1} checks, two SysTick interrupts per profile; Flash and ping {before_ping}/{after_ping} verified',
          flush=True)


if __name__ == '__main__':
    main()
