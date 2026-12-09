"""Compile the exact prepared GOZ-G2T LoadPG routine and compare its return."""

import argparse
import hashlib
import itertools
import json

import apc
from compat.corpus import verify_snapshot
from compat.fixes import prepare_fixed_sources
from compat.goz_shuttle_loadpg import G2T_FIX, G2T_SOURCE_SHA256, routine_bounds
from compat.project import read_source
from run_dma_config import write
from run_f767_goz_uart import EXIT, read_symbols
from run_goz_g2t_irq_org import snapshot_cutoff
from run_goz_g2t_manual_stop import SEEDS
from run_goz_g2t_translate_flags import SPANS, native_code, observe, seeded_words
from test_goz_g2t_loadpg import SOURCE
from test_goz_g2t_translate_flags import TARGET


WORK = apc.ROOT / 'build/goz-g2t-loadpg'
NAME = 'G2TLoadPGProbe'
ARGUMENTS = (0,1,2,3,4,10,11,65535)


def compile_probes():
    source, _ = read_source(SOURCE)
    (prepared,), later, applied = prepare_fixed_sources([SOURCE],[source],[G2T_FIX])
    assert not later and applied[0]['sha256'] == G2T_SOURCE_SHA256
    start, first, end = routine_bounds(source, fix=G2T_FIX)
    assert not prepared[first:end].strip() and prepared[end:end+4] == 'end;'
    routine = prepared[start:end+4]
    module = write(WORK/'inputs/uTranslate.mpas', f'''unit uTranslate;
procedure LoadPG(dval:Word);
function Invoke(dval:Word):DWord;
implementation
{routine}
function Invoke(dval:Word):DWord;
begin LoadPG(dval); Result:=$600D0000 + dval; end;
end.
''')
    program = write(WORK/'inputs'/(NAME+'.mpas'), f'''program {NAME};
uses uTranslate;
begin if Invoke(10)=$600D000A then LoadPG(0); while true do; end.
''')
    for profile in ('debug','release'):
        apc.build(program,[module],WORK/profile,profile,target=TARGET)


def verify():
    native = native_code()
    entry, _, _ = SPANS['loadpg']
    cases = [(dval,seeded_words(seed,index)) for index,(dval,seed) in
             enumerate(itertools.product(ARGUMENTS,SEEDS))]
    for dval,words in cases:
        assert observe(native,entry,EXIT,dval,words)[:2] == ([],words)
    for profile in ('debug','release'):
        folder = WORK/profile
        image = (folder/(NAME+'.bin')).read_bytes()
        symbols = read_symbols(folder/(NAME+'.symbols.txt'))
        for dval,words in cases:
            assert observe(image,symbols['UTRANSLATE_$$_LOADPG$WORD'],EXIT,dval,words)[:2] == ([],words)
            result = observe(image,symbols['UTRANSLATE_$$_INVOKE$WORD$$LONGWORD'],EXIT,dval,words)
            assert result == ([],words,0x600D0000+dval)
        print(profile,len(cases),'exact LoadPG returns and caller results passed. SHA-256',
              hashlib.sha256(image).hexdigest(),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--compile',action='store_true',help='Compile both probes and emulate both profiles')
    modes.add_argument('--compile-only',action='store_true',help='Compile both probes only')
    modes.add_argument('--frontend-only',action='store_true',help='Check the GOZ-G2T import without ARM')
    args = parser.parse_args()
    verify_snapshot(SOURCE.parent)
    if args.frontend_only:
        print(json.dumps(snapshot_cutoff((G2T_FIX,)),ensure_ascii=False))
    else:
        if args.compile or args.compile_only:
            compile_probes()
        if not args.compile_only:
            verify()
    verify_snapshot(SOURCE.parent)


if __name__ == '__main__':
    main()
