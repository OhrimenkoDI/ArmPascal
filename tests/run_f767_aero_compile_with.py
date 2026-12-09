"""Compare the verified Aero15t indexed WITH in neutral ARM and mPARM builds."""

import json
from unittest.mock import patch

import apc
import compare_targets as legacy
from compat.corpus import sha
from compat.goz_window_compile_with import AERO_FIX, PROFILES, TARGET
from compat.targets import get_target
from run_dma_config import write
from run_f767_goz_uart import EXIT, read_symbols
from run_goz_g2t_compile_with import extract_routine, run, scenarios


WORK = apc.ROOT / 'build/aero15t-compile-with'
SNAPSHOT = apc.ROOT / 'legacy-snapshots/autonomy-20261206/Aero15t'
NAME = 'AeroIndexedWithProbe'
OWNER = '''unit uMainVar;
const cMaxProgramLength=1024; cParamMax=8;
type
  TCompilerState=record ProgCount: DWord; end;
  TMainVar=record Leading: DWord; CompileState: TCompilerState; Trailing: DWord; end;
  TArLongInt=array[0..cParamMax-1] of LongInt;
  TArReal=array[0..cParamMax-1] of Real;
  TProgramLines=record CommandDW: DWord; ArLongInt: TArLongInt; ArReal: TArReal; end;
var MainVar:TMainVar;
implementation end.
'''


def verify(image, entry, array, count, cases, *, symbols=None):
    for index, command, expected in cases:
        observed = run(image, entry, EXIT, array, index, command, symbols=symbols, count_address=count)
        assert observed == expected, (index, command, observed, expected)
    return len(cases)


def main():
    owner = SNAPSHOT / 'VarConst/uMainVar.mpas'
    compiler = SNAPSHOT / 'Compile/uCompile.mpas'
    assert (sha(compiler), sha(owner)) == PROFILES[AERO_FIX]
    original = compiler.read_bytes().decode('cp1251').replace('\r\n', '\n')
    methods = (SNAPSHOT / 'Libs/uLibProc.mpas').read_bytes().decode('cp1251').replace('\r\n', '\n')
    routine = extract_routine(original,'procedure','AddCodeLine')
    parsers = [extract_routine(methods,'function',name)
               for name in ('mHexToDWORDHL','mHexToWORDHL','mHexToRealHL')]
    parser_unit = '\n'.join(['unit uLibProc;',*(parser.splitlines()[0] for parser in parsers),
                             'implementation',*parsers,'end.'])
    compile_unit = f'''unit uCompile;
uses uMainVar,uLibProc,uMessage;
var arPrograms:array[0..cMaxProgramLength-1] of TProgramLines;
procedure AddCodeLine(var str:string);
implementation
{routine}
end.
'''
    units = [write(WORK / 'inputs' / f'{name}.mpas', text) for name,text in (
        ('uCompile',compile_unit), ('uMainVar',OWNER), ('uLibProc',parser_unit),
        ('uMessage','unit uMessage; implementation end.'),
    )]
    source = write(WORK / 'inputs' / f'{NAME}.mpas',f'''program {NAME};
uses uCompile;
var Packet: string[255];
begin AddCodeLine(Packet); while true do; end.
''')
    target = get_target(TARGET)
    legacy.WORK = WORK / 'native'
    native = legacy.prepare_native(target)
    native_out, meta = legacy.build_native(native,target,source,units,options=('-SSA','-O11111114'))
    native_symbols = {row['name'].lower():row['address'] for row in meta['symbols']}
    cases = list(scenarios())
    native_matches = verify((native_out / f'{NAME}.bin').read_bytes(),native_symbols['_addcodeline'],
                            native_symbols['_arprograms'],native_symbols['_mainvar']+4,cases)
    report = {'hardwareTested':False, 'nativeTraces':native_matches, 'nativeBinSha256':meta['sha256'],
              'nativeListingSha256':sha(native_out / f'{NAME}.lst'), 'profiles':{}}
    pins = tuple(sha(path) for path in units[:2])
    for profile in ('debug','release'):
        out = WORK / profile
        with patch.dict(PROFILES,{AERO_FIX:pins}):
            meta = apc.build(source,units,out,profile,target=TARGET,fixes=(AERO_FIX,))
        symbols = read_symbols(out / f'{NAME}.symbols.txt')
        entry, = (value for label,value in symbols.items() if label.startswith('UCOMPILE_$$_ADDCODELINE$'))
        matches = verify((out / f'{NAME}.bin').read_bytes(),entry,symbols['U_$UCOMPILE_$$_ARPROGRAMS'],
                         symbols['U_$UMAINVAR_$$_MAINVAR']+4,cases,symbols=symbols)
        report['profiles'][profile] = {'flashBytes':meta['flashBytes'], 'traces':matches, 'sha256':meta['sha256']}
        print(profile,matches,'indexed WITH traces match mPARM')
    (WORK / 'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
