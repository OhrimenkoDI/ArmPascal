"""Verify old and current DMA module pins and the relocated byte read in a neutral image."""
import json
from pathlib import Path
import re
import sys
import tempfile

import check_roket_current as current

sys.path[:0] = [str(current.ROOT), str(current.ROOT/'tmp/testdeps')]
import run_roket_d2_dma_buffers as d2
import run_h7_dma_clock as clock
from compat.corpus import sha, verify_snapshot
from compat.frontend import tokenize
from compat.h743_legacy_dmamux import plan as clock_plan
from compat.roket_d2_dma import buffer_edits


def rejected(function, *args):
    try:
        function(*args)
    except ValueError as exc:
        assert str(exc).startswith('FIX001:'), exc
        return str(exc)
    raise AssertionError('Expected FIX001')


def check(base, work, recent):
    imports = clock.verify_import(base)
    inputs, _, _, _ = d2.build_inputs(base/'RoketPas.mppar')
    sources = [d2.read_source(p)[0] for p in inputs]
    entry = d2.plan(inputs, sources)
    assert entry['sha256'] == {Path(row['source']).stem.lower(): row['sha256'] for row in imports}
    assert all(sha(p) == entry['sha256'][module] for module, p in entry['modules'].items())
    errors = []
    for module in ('uuart4dma', 'uuart7dma'):
        index = next(i for i, p in enumerate(inputs) if p.stem.lower() == module)
        modified = sources.copy()
        modified[index] += ' '
        errors.append(rejected(clock_plan, inputs, modified, {}, []))
        errors.append(rejected(d2.plan, inputs, modified))
        altered = work/inputs[index].name
        altered.write_bytes(inputs[index].read_bytes()+b' ')
        paths = inputs.copy()
        paths[index] = altered
        errors.append(rejected(clock_plan, paths, modified, {}, []))
        errors.append(rejected(d2.plan, paths, modified))
    staged = d2.apply_project([d2.preprocess(s, str(p)) for p, s in zip(inputs, sources)],
                              inputs, [entry], d2.TARGET.name)
    text = staged[index][0]
    matches = re.findall(r'UART7TxSrc\s*:=\s*@UART7DMATXStorage\[2\]\s*;', text, re.I)
    assert len(matches) == int(recent)
    result = dict(sha256=entry['sha256'], errors=errors)
    if not recent:
        return result

    def tokens(source):
        return [t for t in tokenize(source, 'OffsetProbe') if t.kind not in ('comment', 'space', 'directive')]

    for invalid in ('+ 2048', '+ 0 - 1', '+ 2 + 1', '- 1', '+ N', '+ 2.5'):
        bad = sources[index].replace('UART7DMATxBufAddr + 2;', 'UART7DMATxBufAddr '+invalid+';')
        assert bad != sources[index]
        errors.append(rejected(buffer_edits, tokens(bad), 'uart7'))
    errors.append(rejected(buffer_edits, tokens(sources[index].replace('UART7TxSrc : ^byte;', 'UART7TxSrc : ^word;')), 'uart7'))

    probe, registers = d2.program(base/'RoketPas.mppar')
    probe = probe.replace('  Results:', '  UART7TxSrc: ^Byte;\n  Results:')
    probe = probe.replace('  Results[1] :=', '  UART7DMATXStorage[2] := 93;\n  '+matches[0]+
                          '\n  if UART7TxSrc^ <> 93 then while true do;\n  Results[1] :=')
    source = work/(d2.NAME+'.mpas')
    source.write_bytes(probe.replace('\n', '\r\n').encode('ascii'))
    for profile in ('debug', 'release'):
        out = work/profile
        built = d2.apc.build(source, [], out, profile, target=d2.TARGET.name, libraries=(d2.LIBRARY,))
        result[profile] = d2.verify(out, built, registers, check_offset=True)
    return result


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    current.verify()
    legacy = current.ROOT/'build/h743-full-checkpoint/RoketPas/source-verified'
    assert sha(legacy/'corpus-manifest.json') == 'f1c115063dd76a4e07a71899ce8baf7cb1bc98ba8119cea4df8987bb74fbbc41'
    verify_snapshot(legacy)
    root = Path(tempfile.mkdtemp(prefix='d2-revisions-', dir=current.ROOT/'build'))
    print(root, flush=True)
    result = {'hardwareTested': False}
    for label, base in [('legacy', legacy), ('current', current.BASE)]:
        work = root/label
        work.mkdir()
        result[label] = check(base, work, label == 'current')
    current.verify()
    (root/'verified.json').write_text(json.dumps(result, indent=2)+'\n')


if __name__ == '__main__':
    main()
