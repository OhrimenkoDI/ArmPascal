"""Measure one bounded byte scan in existing FPC binaries and local GCC -Os."""
import json
from pathlib import Path

from run_bounded_length_probe import (BASELINE, CANDIDATE, NAME, WORK as PASCAL_WORK,
                                      Probe, apc, get_target, scenarios, sha)


WORK = apc.ROOT/'build/bounded-length-gcc'
INPUT = apc.ROOT/'tests/fixtures/BoundedLengthGcc.c'
GCC_NAME = 'BoundedLengthGcc'
GCC_SCAN = 'GccBoundedLength'
GCC_COLD = 'GccInvalidLength'
GCC_HALT = 'ProbeHalt'


def gcc_build(backend,gnu,target,out):
    out.mkdir(parents=True,exist_ok=True)
    layout = out/'probe.ld'
    layout.write_text(f'''ENTRY({GCC_SCAN})
SECTIONS
{{
  . = {target.flash_base:#x};
  .probe_header : {{ LONG({target.stack_top:#x}); LONG(0); }}
  .text : {{ *(.text*) }}
}}
''',encoding='ascii')

    def tool(name,*args):
        return backend.checked([gnu/f'arm-none-eabi-{name}.exe',*args],out)

    fpu = {'cortex-m4':'fpv4-sp-d16','cortex-m7':'vfpv3-d16'}[target.cpu]
    flags = [f'-mcpu={target.cpu}','-mthumb','-mfloat-abi=softfp',f'-mfpu={fpu}',
             '-Os','-std=c11','-ffreestanding','-ffunction-sections','-fno-unwind-tables',
             '-fno-asynchronous-unwind-tables','-Wall','-Wextra','-Werror']
    tool('gcc',*flags,'-c',INPUT,'-o','probe.o')
    tool('ld','--gc-sections','-T',layout.name,'-o',GCC_NAME+'.elf','probe.o')
    tool('objcopy','-O','binary',GCC_NAME+'.elf',GCC_NAME+'.bin')
    listing = tool('objdump','-d',GCC_NAME+'.elf')
    (out/f'{GCC_NAME}.disasm.txt').write_text(listing,encoding='ascii')
    symbols = tool('nm','-n',GCC_NAME+'.elf')
    (out/f'{GCC_NAME}.symbols.txt').write_text(symbols,encoding='ascii')
    sizes = {parts[3]:int(parts[1],16) for line in tool('nm','-S',GCC_NAME+'.elf').splitlines()
             if len(parts:=line.split())==4 and parts[2].casefold()=='t'}
    assert set(sizes)=={GCC_SCAN,GCC_COLD,GCC_HALT},sizes
    return {'flags':flags, 'scanBytes':sizes[GCC_SCAN], 'errorPathBytes':sizes[GCC_COLD],
            'sha256':sha(out/f'{GCC_NAME}.bin')}


def measure(target,gcc_out):
    pascal_out = PASCAL_WORK/target.name/'release'
    marker = pascal_out/'build-statistics.json'
    pascal_image = pascal_out/f'{NAME}.bin'
    original = {file:sha(file) for file in (marker,pascal_image,pascal_out/f'{NAME}.elf',
                                          pascal_out/f'{NAME}.symbols.txt')}
    stats = json.loads(marker.read_bytes())
    assert stats['profile']=='release' and stats['target']==target.name and '-Os' in stats['optimizationFlags']
    assert stats['sha256']==original[pascal_image]
    pascal = Probe(pascal_out,target)
    gcc = Probe(gcc_out,target,name=GCC_NAME,error=GCC_HALT)
    rows = []
    for payload,terminator,offset in scenarios():
        count = len(payload) if terminator is None else terminator+1
        expected = [(index,1) for index in range(count)]
        traces = {'pascal':pascal.trace(BASELINE,payload,offset),
                  'pascalCompact':pascal.trace(CANDIDATE,payload,offset),
                  'gcc':gcc.trace(GCC_SCAN,payload,offset)}
        for trace in traces.values():
            assert trace.pop('reads')==expected, (target.name,len(payload),terminator,offset,trace)
            assert trace['halted']==(terminator is None)
            assert trace['value']==(201 if terminator is None else terminator)
        rows.append({'capacity':len(payload),'terminator':terminator,'guardGap':offset,
                     'readBytes':count, **traces})
    assert original=={file:sha(file) for file in original}
    sizes = {row['name']:row['bytes'] for row in stats['functions']}
    cold, = (size for name,size in sizes.items() if name.endswith('$_INVALIDLENGTH'))
    return {'sha256':original[pascal_image],'flags':stats['optimizationFlags'],
            'baselineBytes':sizes[BASELINE],'compactScanBytes':sizes[CANDIDATE],
            'compactErrorPathBytes':cold}, rows


def main():
    backend = apc.backend()
    gnu = Path(backend.tools({'root':apc.ROOT})['armGnuBin'])
    compiler = gnu/'arm-none-eabi-gcc.exe'
    inputs = {path:sha(path) for path in (INPUT,compiler)}
    metadata = {'cSourceSha256':inputs[INPUT],'gccSha256':inputs[compiler],
                'gccVersion':backend.checked([compiler,'--version'],apc.ROOT).splitlines()[0],
                'targets':{}}
    for model in ('STM32F401RC','STM32F767ZI'):
        target = get_target(model)
        gcc_out = WORK/model
        gcc = gcc_build(backend,gnu,target,gcc_out)
        pascal,cases = measure(target,gcc_out)
        metadata['targets'][model] = {'pascal':pascal,'gcc':gcc,'cases':cases}
        print(model,len(cases),'cases; code bytes Pascal',pascal['baselineBytes'],
              'compact',pascal['compactScanBytes']+pascal['compactErrorPathBytes'],
              'C/GCC',gcc['scanBytes']+gcc['errorPathBytes'],flush=True)
    assert inputs=={path:sha(path) for path in inputs}
    (WORK/'results.json').write_text(json.dumps(metadata,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
