"""Replace only the two verified platform clock adapters with the owned runtime."""

from hashlib import sha256

from .eth_mmio_f767 import pin_sources


FIX = 'h743-legacy-clock-startup'
LIBRARY = 'clock-hse25-h743'
TARGET = 'STM32H743VI'
UNIT = 'usysteminit'
VERSIONS = {
    'e902076c640039055968c7dec24385f8775d61be609acf63ca967781bc6fbca1',
    '37b45f39043c45be8a0c231a7a0035cef584a44005b4964617286fdce7c76367',
}
SETTINGS = (
    ('Clock_Fix_240MHz', 240_000_000, 'False'),
    ('Clock_Fix_400MHz_', 400_000_000, 'True'),
    ('Clock_Fix_400MHz', 400_000_000, 'False'),
)


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def verify(fixes, target, libraries):
    if FIX in fixes and (target != TARGET or LIBRARY not in libraries):
        fail(f'requires {TARGET} and --library {LIBRARY}')


def plan(inputs, texts, edits, applied):
    from .fixes import fit_fixed_width_edit
    from .frontend import tokenize

    matches = [sha256(path.read_bytes()).hexdigest() for path in inputs if path.stem.casefold() == UNIT]
    if len(matches) != 1 or matches[0] not in VERSIONS:
        fail('requires a verified uSystemInit revision')
    digest, = matches
    selected = pin_sources(inputs, texts, {UNIT: digest}, fail)
    path, source = next((path, source) for path, source in zip(inputs, texts) if str(path) == selected[UNIT])
    implementation, = (token for token in tokenize(source) if token.kind == 'id' and
                       token.text.casefold() == 'implementation')
    wrappers = []
    for name, frequency, sdmmc in SETTINGS:
        wrappers.extend((f'procedure {name}();', 'begin', '  if not APCStartH743Hse25(',
                         f'    {frequency}, {sdmmc}) then Halt(219);', 'end;'))
    wrappers.append('end.')
    edits.setdefault(path, []).append(fit_fixed_width_edit(source, implementation.end, len(source), wrappers))
    applied.append({'id': FIX, 'version': 1, 'source': str(path), 'sha256': digest,
                    'stage': 'before-preprocess',
                    'behavior': 'Preserve the public 240/400 MHz clock entry points without a fixed vendor data address'})
