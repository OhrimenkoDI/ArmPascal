"""Long-lived values across calls where a local pointer hides an imported function."""
from pathlib import Path
from unittest.mock import patch
import json
import re
import run_shadowed_callbacks as short
from run_shadowed_callbacks import ROOT, apc, legacy, digest, execute_target, get_target

WORK = ROOT/'build/long-shadow-1122'
NAME = short.NAME
MARKER = short.MARKER
TARGETS = ('STM32F401CC', 'STM32F401RC', 'STM32G030F6', 'STM32H743VI')


def generate():
    locals_ = ['Acc%02d' % i for i in range(16)]
    lines = ['function Lookup(P:^Byte):Byte;', 'begin', '  Result:=ActiveFn^(P);', 'end;', '',
             'function LocalPick(P:^Byte; Offset:Word):Byte;',
             'var ActiveFn:^Byte;', '    Scratch:Byte;', '    '+','.join(locals_)+':Word;',
             'begin', '  Scratch:=P^;', '  ActiveFn:=@Scratch;']
    for i, name in enumerate(locals_):
        lines.append('  %s:=ActiveFn^+%d;' % (name, i))
    for j in range(16):
        for i, name in enumerate(locals_):
            lines.append('  %s:=%s+Lookup(ActiveFn)+%d;' % (name, name, 3*i+j))
    for i, name in enumerate(locals_):
        lines.append('  Results[Offset+%d]:=%s;' % (i, name))
    lines.extend(['  P^:=ActiveFn^+7;', '  Result:=P^;', 'end;'])
    text = short.MAIN % ('uses Holder;\n', '\n'.join(lines))
    text = text.replace('0..6', '0..38').replace('Results[6]', 'Results[38]')
    text = text.replace('LocalPick(@Cell);', 'LocalPick(@Cell,6);', 1)
    text = text.replace('LocalPick(@Cell);', 'LocalPick(@Cell,22);')
    unit = 'unit Holder;\n'+short.TYPE+short.DECL+'implementation\nend.\n'
    paths = []
    for name, body in ((NAME, text), ('Holder', unit)):
        path = WORK/'inputs'/(name+'.mpas')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.replace('\n', '\r\n').encode('ascii'))
        paths.append(path)
    return paths


EXPECTED = short.EXPECTED + [17*x + 49*i + 296 for x in (19,26) for i in range(16)]


def image(files, target, profile):
    from unicorn import Uc, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP
    out = WORK/target.name/profile
    meta = apc.build(files[0], files[1:], out, profile, target=target.name, legacy_cli_scope=True)
    code = (out/(NAME+'.disasm.txt')).read_text('ascii')
    assert digest(out/(NAME+'.bin')) == meta['sha256']
    assert len(re.findall(r'\bbl(?:\.w)?\s+\w+ <P\$SHADOWFN_\$\$_LOOKUP\$', code)) == 256
    assert len(re.findall(r'\bblx\s+r\d+', code)) >= 4
    symbols = {row[2]: int(row[0], 16) for line in (out/(NAME+'.symbols.txt')).read_text('ascii').splitlines()
               if len(row := line.split()) == 3}
    cell = symbols['U_$P$SHADOWFN_$$_CELL']
    reader = symbols['P$SHADOWFN_$$_READER$PBYTE$$BYTE']
    visits = []
    start = Uc.emu_start

    def observe(uc, pc, size, data):
        address = uc.reg_read(UC_ARM_REG_R0)
        if address != cell:
            assert uc.reg_read(UC_ARM_REG_SP) <= address < target.ram_base + target.ram_bytes
        visits.append((address, uc.mem_read(address, 1)[0]))

    def run(cpu, *args, **kwargs):
        cpu.hook_add(UC_HOOK_CODE, observe, begin=reader, end=reader)
        return start(cpu, *args, **kwargs)

    with patch.object(Uc, 'emu_start', run):
        values, stats = execute_target(out, NAME, len(EXPECTED), MARKER, target)
    assert values == EXPECTED, values
    scratch = visits[1][0]
    assert scratch != cell
    expected = []
    for x in (19, 26):
        expected.append((cell, x))
        expected.extend([(scratch, x)]*256)
    assert visits == expected + [(cell, 33)]
    return dict(sha256=meta['sha256'], compiler=meta['compilerSha256'], cell=cell, scratch=scratch,
                checks=len(values), entries=len(visits), flash=meta['flashBytes'], ram=meta['staticRamBytes'],
                observedStackBytes=stats['observedStackBytes'])


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    files = generate()
    rows = {}
    for cpu in TARGETS:
        target = get_target(cpu)
        rows[cpu] = {profile: image(files, target, profile) for profile in ('debug', 'release')}
        with patch.object(short, 'WORK', WORK), patch.object(short, 'EXPECTED', EXPECTED):
            rows[cpu]['native'] = short.vendor(target, 'import', 'long', files)
    evidence = dict(hardwareTested=False, expected=EXPECTED, inputs={p.name:digest(p) for p in files}, targets=rows)
    (WORK/'verified.json').write_bytes((json.dumps(evidence, indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
