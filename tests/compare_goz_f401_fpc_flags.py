"""Compare FPC optimization flags against the complete, signed GozStend Release."""
import argparse
import json
from pathlib import Path
import struct
from unittest.mock import patch

import apc
from compat import armbuild
from compat.rtl import ensure_compact_rtl
import run_goz_f401_dma1_irq_flags as dma_irq
import run_goz_f401_dshot as dshot
import run_goz_f401_mode_reply as mode_reply
import run_goz_f401_pwm_scales as suite
from run_systick_legacy import sha


ROOT = apc.ROOT
FAVORABLE_SIZE_FLAGS = ('O2-Os', 'O3-Os', 'O4-Os')


def build_matrix(baseline, output):
    backend = apc.backend()
    prior = json.loads((baseline / 'build-result.json').read_bytes())
    target = suite.tim3.TARGET
    assert prior['target'] == target.name and prior['profile'] == 'release'
    rtl = ensure_compact_rtl(backend, target.arch, prior['fpu'])
    generated = baseline / 'generated'
    actual_checked = backend.checked
    rows = []
    for level in ('1', '2', '3', '4'):
        for small in (False, True):
            flags = ('-O' + level, *(['-Os'] if small else []))
            name = 'O' + level + ('-Os' if small else '')
            out = output / name / 'release'

            def checked(command, *args, **kwargs):
                if Path(command[0]).name.lower() == 'ppcrossarm.exe':
                    command = list(command)
                    index = command.index('-O2')
                    command[index:index + 1] = flags
                return actual_checked(command, *args, **kwargs)

            cfg = {'root': ROOT, 'name': 'MyProject', 'source': generated / 'MyProject.pas',
                   'output': out, 'compiler': ROOT / 'fpc-arm/source/compiler/ppcrossarm.exe',
                   'rtl': rtl, 'board': ROOT / 'fpc-arm/board',
                   'unitPaths': [generated, ROOT / 'compat/runtime'],
                   'target': prior['target'], 'fpu': prior['fpu'],
                   'interruptBindings': prior['interruptBindings']}
            with patch.object(backend, 'checked', checked):
                result = armbuild.build(cfg, 'release', backend)
            backend.publish_statistics(cfg, result)
            if name == 'O2':
                assert result['sha256'] == prior['sha256'] == sha(baseline / 'MyProject.bin')
            rows.append({'id': name, 'flags': flags, 'flashBytes': result['flashBytes'],
                         'staticRamBytes': result['staticRamBytes'], 'sha256': result['sha256']})
    return rows


def checks(image):
    data = image.read_bytes()
    target = suite.tim3.TARGET
    full = suite.tim3.full
    symbols = full.symbols_at(image.with_suffix('.symbols.txt'))
    init = {}
    tim3 = suite.tim3.trace_timer(data, symbols, init_statistics=init)
    adxl = full.adxl.simulate(data, target, symbols, steps=full.adxl.source_audit())
    commands, command_counts = suite.commands.trace(suite.commands.arm_model(image))
    greeting, greeting_counts = suite.greeting.trace(suite.greeting.arm(image))
    dma2 = suite.dma2.arm_trace(image)
    isr = dma_irq.exercise(image, 1)
    dshot_steps = dshot.verify(dshot.arm(image))
    assert not any(alias_reads for _, alias_reads in dshot_steps)
    results = {
        'tim3': tim3,
        'adxl': {key: adxl[key] for key in ('startup', 'frames', 'filterStepsPerCycle', 'restartStep')},
        'commands': commands,
        'greeting': greeting,
        'mode': mode_reply.trace_replies(image),
        'telemetry': suite.packing.trace_packets(image),
        'HX711': suite.hx711.capture(suite.hx711.make_arm_sender(image), suite.hx711.samples()),
        'dma2': {key: dma2[key] for key in ('events', 'configBitWrites')},
        'clock': full.clock.run_startup(data, target, symbols),
        'dma1Irq': {key: {k: v for k, v in row.items() if k != 'instructions'} for key, row in isr.items()},
    }
    counters = {
        'initTIM3': init['instructions'],
        'initUSART1DMA2': dma2['instructions'],
        'dshotInterrupt': isr[(4, 4, True)]['instructions'],
        'dshotInstructions': [min(steps for steps, _ in dshot_steps), max(steps for steps, _ in dshot_steps)],
        'commandBounds': command_counts,
        'greeting': greeting_counts,
        'pwm': suite.trace(suite.arm(image))['instructionCounts'],
    }
    return results, counters


def verify_matrix(output, images):
    baseline, baseline_counts = checks(output / 'O2/release/MyProject.bin')
    candidates = []
    for option in FAVORABLE_SIZE_FLAGS:
        tested, counts = checks(output / option / 'release/MyProject.bin')
        different = sorted(key for key in baseline if baseline[key] != tested[key])
        row = {'id': option, 'different': different, 'counters': counts,
               'matched': sorted(set(baseline) - set(different))}
        if 'telemetry' in different:
            changes = [index for index, (old, new) in enumerate(zip(baseline['telemetry'], tested['telemetry'], strict=True))
                       if old != new]
            row['telemetryMismatches'] = len(changes)
            record, buffer = suite.packing.PLACEMENTS[changes[0] % len(suite.packing.PLACEMENTS)]
            row['firstTelemetryMismatch'] = {
                'case': changes[0],
                'recordOffset': record,
                'packetOffset': buffer,
                'beforeRpmBinary32': f"{struct.unpack_from('<I', baseline['telemetry'][changes[0]], record + 28)[0]:08x}",
                'afterRpmBinary32': f"{struct.unpack_from('<I', tested['telemetry'][changes[0]], record + 28)[0]:08x}",
                'beforeCrc': baseline['telemetry'][changes[0]][buffer + 63],
                'afterCrc': tested['telemetry'][changes[0]][buffer + 63],
            }
        candidates.append(row)
        print(option, different or 'all checks matched', flush=True)
    return {'baselineCounts': baseline_counts, 'verified': candidates, 'images': images,
            'hardwareAccessed': False,
            'testedChecks': {'dshotInputsPerImage': 6240, 'dma1Irq': 34, 'tim3Transitions': 196, 'modeCommands': 30,
                             'commands': 78, 'greeting': 8, 'HX711': 120, 'telemetry': 120}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--reuse', action='store_true', help='Verify an existing matrix without rebuilding')
    args = parser.parse_args()
    args.baseline = args.baseline.resolve()
    args.output = args.output.resolve()
    matrix = args.output / 'flags.json'
    if args.reuse:
        images = json.loads(matrix.read_bytes())
        for row in images:
            assert sha(args.output / row['id'] / 'release/MyProject.bin') == row['sha256']
    else:
        images = build_matrix(args.baseline, args.output)
        matrix.write_text(json.dumps(images, indent=2) + '\n', encoding='utf-8')
    report = verify_matrix(args.output, images)
    (args.output / 'verification.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
