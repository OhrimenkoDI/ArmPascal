"""Verify bounded ARM barrier syntax, instruction encodings and ordered MMIO."""

import json
import re

import apc
from compat.corpus import analyse_project, verify_snapshot
from compat.frontend import CompatibilityError, translate
from compat.targets import TARGETS
import run_dma_config as config
import run_record_layout as layout
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT/'build/arm-barriers'
NAME = 'BarrierProbe'
MARKER = config.MARKER
F401_MMIO = 0x40000434


def input_source(mmio):
    decl = f'var Counter: dword; absolute ${F401_MMIO:X}; volatile; sfr;' if mmio else 'var Counter:dword;'
    path = WORK/'inputs'/('f401' if mmio else 'core')/(NAME+'.mpas')
    return config.write(path, f'''program {NAME};
{decl}
var Results: array[0..1] of dword;
procedure ObserveBarriers;
begin
  Counter := 12;
  asm
    DSB
    ISB
  end;
  Results[0] := Counter;
  asm DMB end;
  Nop();
end;
begin
  ObserveBarriers;
  Results[1]:=${MARKER:X};while true do;
end.
''')


def rejects():
    requests = [('operand','asm dsb sy end;'), ('label','asm L: dsb end;'),
                ('call','asm bl Helper end;'), ('mixed','asm\n dsb\n nop\n end;'),
                ('same-line','asm dsb isb end;'), ('empty','asm end;')]
    for label,block in requests:
        try:
            translate(f'program Test; begin {block} end.',target='STM32F401RC')
        except CompatibilityError as exc:
            assert exc.code == 'MP009', (label,exc)
        else:
            raise AssertionError(label)
    return [label for label,_ in requests]


def servo_snapshot():
    snap = ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM'
    verify_snapshot(snap)
    deps = json.loads((ROOT/'reports/include-dependencies.json').read_bytes())['bindings']
    inventory = analyse_project(snap/'ServoEEPROM.mppar',snap,[ROOT/p for p in
                                deps.get('ServoEEPROM/ServoEEPROM.mppar',[])])
    verify_snapshot(snap)
    return {'accepted':inventory['frontendAccepted'], 'modules':inventory['sourceModules'],
            'diagnostics':{m['path']:m['diagnostic'] for m in inventory['modules'] if m.get('diagnostic')},
            'sourceSha256':sha(snap/'uFlash.mpas')}


def main():
    images = []
    for target in TARGETS.values():
        mmio = target.name.startswith('STM32F401')
        source = input_source(mmio)
        for profile in ('release','debug'):
            out = WORK/target.name/profile
            build = apc.build(source, [], out, profile, target=target.name)
            asm = (out/(NAME+'.disasm.txt')).read_text(encoding='ascii')
            routine = re.search(r'<P\$BARRIERPROBE_\$\$_OBSERVEBARRIERS>:\n(.*?)(?:\n\n|\Z)',asm,re.S|re.I)[1]
            sequence = list(re.finditer(r'\b(?:dsb|isb|dmb)\b[^\n]*',routine.lower()))
            assert [op[0].split()[0] for op in sequence] == ['dsb','isb','dmb'], routine
            if mmio:
                assert re.search(r'\bstr(?:\.\w+)?\s', routine[:sequence[0].start()])
                assert re.search(r'\bldr(?:\.\w+)?\s', routine[sequence[1].end():sequence[2].start()])
            if mmio:
                actual,_ = config.observe(out,target,[('write',F401_MMIO,4,12),('read',F401_MMIO,4,12)],
                                          image_name=NAME)
            else:
                actual,_ = layout.observe(out,NAME,1,MARKER,target)
            assert actual == [12]
            images.append({'target':target.name,'profile':profile,'imageSha256':build['sha256'],
                           'barriers':['DSB','ISB','DMB'],'mmioChecked':mmio})
    report = {'status':'passed','hardwareAccessed':False,'images':images,
              'unsupportedAsm':rejects(),'servoEEPROM':servo_snapshot()}
    assert 'uFlash.mpas' not in report['servoEEPROM']['diagnostics']
    (ROOT/'reports/arm-barriers.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(len(images),'ARM images passed; ServoEEPROM uFlash accepted by the frontend.')


if __name__ == '__main__':
    main()
