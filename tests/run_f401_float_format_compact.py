"""Check the direct string formatter and measure the full GozStend image."""

import json
import re
from unittest.mock import patch

import apc
from compat.targets import TARGETS
import run_f401_sqrt_compact as baseline
import run_float_format as formatter
import run_goz_f401_pwm_cases as pwm
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha


ROOT = apc.ROOT
WORK = ROOT / 'build/parallel-f401-size/float-format'
REPORT = ROOT / 'reports/f401-float-format-compact.json'


def routine_stats(folder):
    stats = json.loads((folder / 'build-statistics.json').read_bytes())
    routine, = (row for row in stats['functions'] if row['name'].startswith('MIKROSTRINGS_$$_MIKROFLOATTOSTR'))
    asm = (folder / 'MyProject.disasm.txt').read_text(encoding='ascii')
    header = f'<{routine["name"]}>:'
    instructions = asm.split(header, 1)[1].split('\n\n', 1)[0]
    return {'instructionBytes': routine['instructionBytes'],
            'divisionSites': len(re.findall(r'\budiv\b', instructions))}


def compare_goz():
    native = json.loads((ROOT / 'reports/goz-f401-native-debug.json').read_bytes())
    inputs = ROOT / native['runPath'] / 'inputs'
    for name, digest in native['sourceHashes'].items():
        assert sha(inputs / name) == digest, name
    saved = json.loads(baseline.REPORT.read_bytes())
    before = {row['profile']: row for row in saved['gozstend']}
    with patch.object(tim3, 'WORK', WORK / 'gozstend'):
        profiles = tim3.compare_images(tim3.BASELINE, inputs / 'F401.mppar', extra_fixes=[pwm.FIX])
    for result in profiles:
        profile = result['profile']
        original = before[profile]
        old_out = baseline.WORK / 'gozstend' / profile
        new_out = WORK / 'gozstend' / profile
        assert sha(old_out / 'MyProject.bin') == original['imageSha256']
        assert result['traceSha256'] == original['traceSha256']
        assert result['staticRamBytes'] == original['staticRamBytes']
        old, new = routine_stats(old_out), routine_stats(new_out)
        assert result['flashBytes'] < original['flashBytes']
        assert new['instructionBytes'] < old['instructionBytes']
        assert new['divisionSites'] == old['divisionSites'] - 2
        result.pop('beforeFlashBytes')
        result.update(oldFlashBytes=original['flashBytes'], oldImageSha256=original['imageSha256'],
                      oldFormatter=old, formatter=new)
        print(profile, old, '->', new, original['flashBytes'], '->', result['flashBytes'], 'bytes', flush=True)
    return profiles


def verify_formatter():
    oracle_path = ROOT / 'reports/float-format-investigation.json'
    oracle = json.loads(oracle_path.read_bytes())
    assert oracle['status'] == 'passed'
    for path, digest in oracle['sourceHashes'].items():
        assert sha(ROOT / path) == digest, path
    rows = {name: [row for row in target['finite']['rows'] if int(row['bits'], 16) & 0x7fffffff < 0x4f000000]
            for name, target in oracle['targets'].items()}
    report = {'oracleSha256': sha(oracle_path), 'images': [], 'negative': []}
    with patch.object(formatter, 'WORK', WORK / 'probes'):
        source, unit = formatter.prepare(rows['STM32G030F6'])
        for target in TARGETS.values():
            assert [row['bits'] for row in rows[target.name]] == [row['bits'] for row in rows['STM32G030F6']]
            for profile in ('debug', 'release'):
                out = formatter.WORK / target.name / profile
                build = apc.build(source, [unit], out, profile, target=target.name)
                execution = formatter.observe(out, target, rows[target.name])
                assert sha(out / 'FloatFormatChecked.bin') == build['sha256']
                report['images'].append({'target': target.name, 'profile': profile,
                                         'sha256': build['sha256'], **execution})
            print(target.name, len(rows[target.name]), 'native values, both profiles', flush=True)
        formatter.exact_capacity(report)
        formatter.negatives(report)
    return report


def main():
    report = {'status': 'passed', 'hardwareAccessed': False,
              'gozstend': compare_goz(), 'probes': verify_formatter()}
    REPORT.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
