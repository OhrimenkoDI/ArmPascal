"""Bind the 24 binary32 trig calls in each pinned STM32F767 project."""

from .eth_mmio_f767 import pin_sources


FIX = 'goz-shuttle-legacy-trig'
G2T_FIX = 'goz-g2t-legacy-trig'
UNIT = 'APCGozShuttleTrig'
TARGET = 'STM32F767ZI'
MODULES = {
    'umaincycle': '8be242abeccd0d183ab3015bf1ad9fc2a3358059c56f794a7c4f2cf03299b82e',
    'ulighthouse': 'e0ba3bab3d8939ac519b1ccb3e9f5bdc9f5a6a45029320fd917bedefae2e70cb',
    'unavicam': 'c6816784aaf82a09867f2a517a8fe2ce3b412ce4b9c51637699603c273485e42',
    'usickdata': 'bdf81e9181b77a94006ca5039fe0b980b19ce186d9fb95b80d6110b3b551e23a',
    'utrack': '838a601b402b72302240f9a90309f1bfa4fa7b3e489af567102f1c7b14d34318',
}
CALL_COUNTS = {'umaincycle': 2, 'ulighthouse': 9, 'unavicam': 10, 'usickdata': 1, 'utrack': 2}
ARGUMENTS = {
    'umaincycle': (
        ('cos ( mainvar . programline . arreal [ 0 ] * deg )', 'deg', UNIT + '.RadiansPerDegree', 1),
        ('sin ( mainvar . programline . arreal [ 0 ] * deg )', 'deg', UNIT + '.RadiansPerDegree', 1),
    ),
    'ulighthouse': (
        ('ang := ang1 * deg ;', 'deg', UNIT + '.RadiansPerDegree', 1),
        ('ang := ang2 * deg ;', 'deg', UNIT + '.RadiansPerDegree', 1),
        ('sin ( 25.0 * deg )', '25.0 * deg', UNIT + '.LighthouseLimitRadians', 1),
    ),
    'unavicam': (
        ('cam . an2 * deg', 'deg', UNIT + '.RadiansPerDegree', 2),
        ('mainvareeprommemdfifrontpark * deg', 'deg', UNIT + '.RadiansPerDegree', 4),
        ('mainvareeprommemdfibackpark * deg', 'deg', UNIT + '.RadiansPerDegree', 4),
    ),
    'usickdata': (
        ('vvvvdan := cszeangularstep * real ( pred ) ;',
         'cszeangularstep', UNIT + '.LidarStepRadians', 1),
    ),
    'utrack': (
        ('fi4 * deg', 'deg', UNIT + '.RadiansPerDegree', 2),
    ),
}


G2T_MODULES = {
    'umaincycle': '1a131e9a5e2b4c532a2d9ea4b98748313b615ba784c31be7b00ffaed96be89db',
    'ulighthouse': '7fcde927fe6ea275833f4441a4f9447ec8aa321dec0b985416117dc755a2ad85',
    'unavicam': 'a8319287121699d93d760e51b10b1017070f76a7c96de17ba36c569f4464986a',
    'usickdata': 'c72e564c4d35b1d7556a39cfdeeda8d8e30f58734e26ae67984f68f4e131f905',
    'utrack': '236c4631f361266d9ba295d92ca280d935312090a295f5f7d684c4b48b3f5a65',
}
G2T_ARGUMENTS = {
    **ARGUMENTS,
    'unavicam': (
        ARGUMENTS['unavicam'][0],
        ('mainvar . eeprommem . dfifrontpark * deg', 'deg', UNIT + '.RadiansPerDegree', 4),
        ('mainvar . eeprommem . dfibackpark * deg', 'deg', UNIT + '.RadiansPerDegree', 4),
    ),
}
PROFILES = {
    FIX: ('goz-shuttle', MODULES, ARGUMENTS),
    G2T_FIX: ('goz-g2t', G2T_MODULES, G2T_ARGUMENTS),
}


def fail(detail, fix=FIX):
    raise ValueError(f'FIX001: {fix} {detail}')


def module_edits(source, name, fix=FIX):
    from .frontend import tokenize

    tokens = [token for token in tokenize(source) if token.kind not in ('comment', 'space')]
    keys = [token.text.casefold() for token in tokens]
    if keys[:4] != ['unit', name, ';', 'uses']:
        fail(f'requires the original USES clause in {name}', fix)
    use = tokens[3].end
    result = [(use, use, f' {UNIT},')]
    trig = {'sin': f'{UNIT}.LegacySin', 'cos': f'{UNIT}.LegacyCos'}
    calls = [(token.start, token.end, trig[keys[i]]) for i, token in enumerate(tokens[:-1])
             if keys[i] in trig and keys[i + 1] == '(']
    if len(calls) != CALL_COUNTS[name]:
        fail(f'expected {CALL_COUNTS[name]} Sin/Cos call sites in {name}', fix)
    result.extend(calls)

    for context, operand, replacement, expected in PROFILES[fix][2][name]:
        pattern = context.split()
        digits = operand.split()
        offset = pattern.index(digits[0])
        occurrences = [i for i in range(len(keys) - len(pattern) + 1)
                       if keys[i:i + len(pattern)] == pattern]
        if len(occurrences) != expected or pattern[offset:offset + len(digits)] != digits:
            fail(f'expected {expected} references to {context} in {name}', fix)
        for start in occurrences:
            first = start + offset
            last = first + len(digits) - 1
            result.append((tokens[first].start, tokens[last].end, replacement))
    return result


def plan(inputs, texts, edits, applied, *, fix=FIX):
    layout, expected, _ = PROFILES[fix]
    modules = pin_sources(inputs, texts, expected, lambda detail: fail(detail, fix))
    names = {path: name for name, path in modules.items()}
    for path, text in zip(inputs, texts):
        if str(path) in names:
            edits.setdefault(path, []).extend(module_edits(text, names[str(path)], fix))
    applied.append({
        'id': fix,
        'version': 1,
        'stage': 'frontend',
        'source': modules['umaincycle'],
        'sha256': expected['umaincycle'],
        'requirements': {modules[name]: digest for name, digest in expected.items() if name != 'umaincycle'},
        'behavior': f'Preserve the measured binary32 Sin/Cos and angle operands in {layout}',
    })


def verify_target(applied, target, fpu, layout):
    for row in applied:
        fix = row['id']
        if fix in PROFILES:
            expected_layout, _, _ = PROFILES[fix]
            if (target, fpu, layout) != (TARGET, 'VFPV3_D16', expected_layout):
                fail(f'requires the STM32F767ZI hardware FPU and {expected_layout} memory layout', fix)
