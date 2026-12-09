"""Compare every DShot command and verify buffer stores in linked GozStend images."""
import argparse
import collections
import json
from pathlib import Path
import random
import re
import struct
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_LR,UC_ARM_REG_SP
import run_goz_f401_dma1_irq_flags as dma
import run_goz_f401_real32 as real
import run_goz_f401_tim3 as tim3
from run_systick_legacy import sha

root=tim3.ROOT
PULSES = ((32, 65), (0, 65535), (17, 17))
rng=random.Random(2048)
NUMBERS = (*range(2048), 2048, 2049, 4095, 4096, 32767, 32768, 65534, 65535,
           *(rng.randrange(2048, 65536) for _ in range(24)))

def arm(path):
    cpu,symbols,stop=dma.model(path)
    return cpu,stop,symbols[tim3.PREFIX+'SAVECHANEL$TARTIM$WORD'],[symbols[tim3.VAR_PREFIX+'VARCW'+str(i)] for i in range(2)]

def mparm(oracle):
    cpu,stop,_,_=real.build_native_model(oracle)
    listing=(root/oracle['artifacts']['lst']['path']).read_text('cp1251')
    entry=int(re.search(r'^_SaveChanel:\n(?:;[^\n]*\n)*0x(\w+)',listing,re.M)[1],16)
    labels=[int(re.search(rf'^0x(\w+)\s+\[2\]\s+uTim3DMA401_VarCW{i}\s*$',listing,re.M)[1],16) for i in range(2)]
    return cpu,stop,entry,labels

def pulse_widths(number,pair):
    if number>=2048:
        return (0,)*16
    data=number<<1
    crc=(data^(data>>4)^(data>>8))&15
    frame=data*16+crc
    return tuple(pair[(frame>>shift)&1] for shift in range(15,-1,-1))

def verify(model):
    cpu,stop,entry,scalars=model
    stack=cpu.reg_read(UC_ARM_REG_SP)
    buffer=0x20007040
    ram_alias=0x22000000
    cpu.mem_map(ram_alias,tim3.TARGET.ram_bytes*32)
    rows=[]
    writes=[]
    steps=0
    bit_band_reads=0
    def instruction(core,pc,width,user):
        nonlocal steps
        if pc==stop:
            core.emu_stop()
        else:
            steps+=1
    def buffer_write(core,access,address,width,value,user):
        writes.append((address-buffer,width,value))
    def bit_read(core,access,address,width,value,user):
        nonlocal bit_band_reads
        bit_band_reads+=1
        byte,bit=divmod((address-ram_alias)//4,8)
        assert width==4 and address%4==0
        flag=(core.mem_read(tim3.TARGET.ram_base+byte,1)[0]>>bit)&1
        core.mem_write(address,struct.pack('<I',flag))
    cpu.hook_add(UC_HOOK_CODE,instruction)
    cpu.hook_add(UC_HOOK_MEM_WRITE,buffer_write,begin=buffer-4,end=buffer+153)
    cpu.hook_add(UC_HOOK_MEM_READ,bit_read,begin=ram_alias,end=ram_alias+tim3.TARGET.ram_bytes*32-1)
    for pair in PULSES:
        for location,word in zip(scalars,pair):
            cpu.mem_write(location,struct.pack('<H',word))
        for number in NUMBERS:
            cpu.mem_write(buffer-4,b'Z'*158)
            writes.clear()
            steps=bit_band_reads=0
            for reg,value in ((UC_ARM_REG_R0,buffer),(UC_ARM_REG_R1,number),(UC_ARM_REG_LR,stop|1)):
                cpu.reg_write(reg,value)
            cpu.emu_start(entry|1,0,count=4000)
            assert cpu.reg_read(UC_ARM_REG_PC)==stop and cpu.reg_read(UC_ARM_REG_SP)==stack
            expected=pulse_widths(number,pair)
            assert writes==[(i*2,2,x) for i,x in enumerate(expected)],(number,pair,writes,expected)
            assert bytes(cpu.mem_read(buffer-4,158))==b'Z'*4+struct.pack('<16H',*expected)+b'Z'*122
            rows.append((steps,bit_band_reads))
    return rows

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    oracle = json.loads((root / 'reports/goz-f401-native-debug.json').read_bytes())['runs'][0]
    native = verify(mparm(oracle))
    summary = {
        'casesPerImage': len(native),
        'numberOfInputs': len(NUMBERS),
        'pulsePairs': PULSES,
        'nativeSha256': oracle['artifacts']['bin']['sha256'],
        'hardwareAccessed': False,
        'profiles': [],
    }
    for profile in ('release', 'debug'):
        reference, image = (path / profile / 'MyProject.bin' for path in (args.before, args.after))
        baseline, candidate = [verify(arm(path)) for path in (reference, image)]
        assert not any(bits for _, bits in candidate)
        deltas = collections.Counter(new - old for (old, _), (new, _) in zip(baseline, candidate, strict=True))
        assert max(deltas) <= 0
        old_irq, new_irq = [dma.exercise(path, 1) for path in (reference, image)]
        assert old_irq.keys() == new_irq.keys()
        for tag in old_irq:
            for field in ('events', 'channels', 'saved'):
                assert old_irq[tag][field] == new_irq[tag][field], (profile, tag, field)
        valid_pairs = [(before, after) for i, (before, after) in enumerate(zip(baseline, candidate, strict=True))
                       if NUMBERS[i % len(NUMBERS)] < 2048]
        assert all(bits == 15 for ((_, bits), _) in valid_pairs)
        old_steps, new_steps = zip(*[(before[0], after[0]) for before, after in valid_pairs])
        summary['profiles'].append({
            'profile': profile,
            'beforeSha256': sha(reference),
            'afterSha256': sha(image),
            'beforeValidInstructions': [min(old_steps), max(old_steps)],
            'afterValidInstructions': [min(new_steps), max(new_steps)],
            'deltaHistogram': dict(sorted(deltas.items())),
            'dmaIrqScenarios': len(new_irq),
            'activeDShotIrqInstructions': {
                'before': old_irq[(4, 4, True)]['instructions'],
                'after': new_irq[(4, 4, True)]['instructions'],
            },
        })
    encoded = json.dumps(summary, indent=2) + '\n'
    if args.report:
        args.report.write_text(encoded, encoding='utf-8')
    else:
        print(encoded, end='')


if __name__ == '__main__':
    main()
