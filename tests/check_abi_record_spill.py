"""SD21: mixed stack arguments and a writable, by-value 12-byte Pascal record."""
from pathlib import Path
import hashlib
import json
import random
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tmp/testdeps')]
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn import arm_const as arm
from compat.rtl import fpv4_thumb2, fpv4_square, sha
from compat.compiler_identity import identify
from emulator_version import engine_info
from compat.targets import get_target
from compare_targets import machine
import apc

WORK = ROOT/'build/abi-stage-1040'
COMPILER = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
NAME = 'RecordSpill'
TARGETS = ('STM32F401CC','STM32F103RB','STM32F767ZI','STM32H743VI')
MASK = 0xFFFFFFFF
MARKER = 0x6031CA11
# A record crosses the last two argument registers, or follows six scalars.
HEADERS = {
    'Across':'AtIndex:Word;Tag:Byte;Parcel:TPacket;Delta:SmallInt;Flag:Word;Extra:DWord;Last:LongInt',
    'Beyond':'AtIndex:Word;Tag:Byte;Delta:SmallInt;Flag:Word;Extra:DWord;Last:LongInt;Parcel:TPacket',
}
FIELDS = ('HeaderId','Wide','ByteLo','ByteHi','Tail')
WORDS = ('Tag','Delta','Flag','Extra','Last')+tuple('Parcel.'+n for n in FIELDS)
WORDS += ('Parcel.HeaderId','Parcel.Wide','Parcel.ByteLo','Parcel.ByteHi','Parcel.Tail')
LOCALS = tuple('Item.'+n for n in FIELDS)+('KeepByte','KeepSmall','KeepWord','KeepWide','KeepLong','Returned')
STRIDE = 2*(len(WORDS)+len(LOCALS))


def samples():
    rng = random.Random(0x5D21)
    rows = [(0,0,0,0,0),(MASK,255,-32768,65535,-2147483647),(0x80000000,128,32767,32768,2147483647),
            (0x1234ABCD,239,-257,0xFEDA,-1)]
    for _ in range(28):
        rows.append((rng.getrandbits(32),rng.getrandbits(8),rng.randrange(-32768,32768),
                     rng.getrandbits(16),rng.randrange(-2147483647,2147483648)))
    return rows


def expected():
    values, calls = [], []
    for token,tag,delta,flag,last in samples():
        raw = (token,flag,tag,tag^255,token^0xA55A00FF)
        changed = (token^MASK,flag^65535,tag^255,tag,raw[-1]^MASK)
        for label in HEADERS:
            base = len(values)
            args = (tag,delta,flag,token,last)
            calls.append((label,base,args,raw))
            values.extend(args+raw+changed+raw+args+(changed[0]^raw[-1]^token,))
    return [v&MASK for v in values], calls


def source_bytes():
    text = f"""program {NAME};
type TPacket=record
  HeaderId:DWord;
  Wide:Word;
  ByteLo,ByteHi:Byte;
  Tail:DWord;
end;
var Results:array[0..{len(samples())*STRIDE}] of DWord;
"""
    for label,header in HEADERS.items():
        text += f'function {label}({header}):DWord;\nbegin\n'
        for i,expr in enumerate(WORDS):
            if i == 10:
                text += """  Parcel.HeaderId:=Parcel.HeaderId xor $FFFFFFFF;
  Parcel.Wide:=Parcel.Wide xor $FFFF;
  Parcel.ByteLo:=Parcel.ByteLo xor $FF;
  Parcel.ByteHi:=Parcel.ByteHi xor $FF;
  Parcel.Tail:=Parcel.Tail xor $FFFFFFFF;
"""
            text += f'  Results[AtIndex+{i}]:={expr};\n'
        text += '  Result:=Parcel.HeaderId xor (Parcel.Tail xor $FFFFFFFF) xor Extra;\nend;\n'
    text += """procedure Drive(Base:Word;Token:DWord;X:Byte;S:SmallInt;Y:Word;N:LongInt);
var Item:TPacket;
    KeepByte:Byte;
    KeepSmall:SmallInt;
    KeepWord:Word;
    KeepWide,Returned:DWord;
    KeepLong:LongInt;
begin
  Item.HeaderId:=Token;
  Item.Wide:=Y;
  Item.ByteLo:=X;
  Item.ByteHi:=X xor $FF;
  Item.Tail:=Token xor $A55A00FF;
  KeepByte:=X;
  KeepSmall:=S;
  KeepWord:=Y;
  KeepWide:=Token;
  KeepLong:=N;
"""
    for idx,call in enumerate(('Across(Base,X,Item,S,Y,Token,N)',
                               f'Beyond(Base+{STRIDE//2},X,S,Y,Token,N,Item)')):
        text += '  Returned:='+call+';\n'
        for i,expr in enumerate(LOCALS):
            text += f'  Results[Base+{idx*STRIDE//2+len(WORDS)+i}]:={expr};\n'
    text += 'end;\nbegin\n'
    for i,(token,tag,delta,flag,last) in enumerate(samples()):
        text += f'  Drive({i*STRIDE},\x24{token:08X},{tag},{delta},{flag},{last});\n'
    text += f'  Results[{len(samples())*STRIDE}]:=\x24{MARKER:08X};\n  while True do;\nend.\n'
    return text.replace('\n','\r\n').encode('ascii')


def build_private_rtl(target, info, gnu):
    """Build only the three required compact units in the test directory."""
    arch, fpu = target.arch, info['fpu']
    src = ROOT/'fpc-arm/source/rtl'
    rtl = WORK/'private-rtl'/f'{arch}-{fpu}'
    rtl.mkdir(parents=True,exist_ok=True)
    inputs = dict(architecture=arch, fpu=fpu, compilerSha256=sha(COMPILER),
                  assemblerSha256=sha(gnu/'arm-none-eabi-as.exe'),
                  baseRtl=info['rtlFingerprint'], abiFlag='-CaEABI',
                  testSha256=sha(Path(__file__)))
    includes = [src/v for v in ('inc','arm','embedded','objpas')]
    if fpu=='FPV4_S16':
        overlay = rtl/'includes'
        overlay.mkdir(exist_ok=True)
        thumb = overlay/'thumb2.inc'
        thumb.write_bytes(fpv4_square(fpv4_thumb2((src/'arm/thumb2.inc').read_bytes())))
        inputs['thumb2Sha256'] = sha(thumb)
        includes.insert(0,overlay)
    flags = ['-n','-Tembedded','-Cp'+arch,'-Cf'+fpu,inputs['abiFlag'],'-O2','-CX','-Ur','-Xr',
             '-darm','-FD'+str(gnu),'-XParm-none-eabi-','-Fu'+str(rtl),'-FU'+str(rtl),'-FE'+str(rtl)]
    flags.extend('-Fi'+str(folder) for folder in includes)
    units = {'embedded/system.pp':['-Us','-Sg','@'+str(src/'embedded/system.cfg'),'-SfNORESOURCES'],
             'objpas/objpas.pp':[], 'embedded/heapmgr.pp':[]}
    commands, artifacts = [], {}
    for unit, options in units.items():
        cmd = [str(COMPILER),*flags,*options,str(src/unit)]
        result = subprocess.run(cmd,cwd=rtl,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120)
        if result.returncode:
            raise RuntimeError(result.stdout.decode(errors='replace'))
        commands.append(cmd)
        for suffix in ('.ppu','.o'):
            artifact = Path(unit).stem+suffix
            artifacts[artifact] = sha(rtl/artifact)
    fingerprint = hashlib.sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()
    marker = dict(status='passed',inputs=inputs,fingerprint=fingerprint,commands=commands,artifacts=artifacts)
    (rtl/'rtl-result.json').write_text(json.dumps(marker,indent=2),encoding='utf-8')
    assert identify(COMPILER,rtl,arch,fpu)['rtlFingerprint']==fingerprint
    return rtl, marker


def explicit_eabi(base, out, target, info, runtimes):
    """Use the same generated source and startup, with separate RTL and PPUs."""
    out.mkdir(parents=True,exist_ok=True)
    gnu = Path(apc.backend().tools({'root':ROOT})['armGnuBin'])
    key = info['rtlFingerprint']
    if key not in runtimes:
        runtimes[key] = build_private_rtl(target,info,gnu)
    rtl, meta = runtimes[key]
    assert all(sha(rtl/name)==digest for name,digest in meta['artifacts'].items())
    commands = []
    def run(*cmd):
        commands.append(list(map(str,cmd)))
        p = subprocess.run(commands[-1],cwd=out,capture_output=True,text=True,timeout=60)
        if p.returncode:
            raise RuntimeError(p.stdout+p.stderr)
        return p.stdout
    generated = base/'generated'
    board = base/'core-board'
    run(gnu/'arm-none-eabi-as.exe','-mcpu='+target.cpu,'-mthumb','-o','startup.o',board/'startup.s')
    common = [COMPILER,'-n','-Tembedded','-Cp'+target.arch,'-Cf'+info['fpu'],'-CaEABI',
              *info['optimizationFlags'],'-CX','-XX','-g','-gw2','-FD'+str(gnu),'-XParm-none-eabi-',
              '-Fu'+str(rtl),'-Fu'+str(out),'-Fo'+str(out),'-FU'+str(out),'-FE'+str(out),
              '-Fu'+str(generated),'-Fu'+str(ROOT/'compat/runtime')]
    run(*common,'-B','-Ur',board/(target.unit+'.pp'))
    run(*common,'-B','-Wp'+target.linker_device,'-o'+NAME,generated/(NAME+'.pas'))
    run(gnu/'arm-none-eabi-objcopy.exe','-O','binary',NAME+'.elf',NAME+'.bin')
    for tool,flag,suffix in [('nm','-n','symbols'),('objdump','-d','disasm')]:
        (out/(NAME+'.'+suffix+'.txt')).write_text(run(gnu/('arm-none-eabi-'+tool+'.exe'),flag,NAME+'.elf'))
    (out/'commands.json').write_text(json.dumps(commands,indent=2))
    return meta['fingerprint']


def observe(out,target,convention):
    image = (out/(NAME+'.bin')).read_bytes()
    initial,reset = struct.unpack_from('<II',image)
    assert initial==target.stack_top and target.flash_base<=reset<target.flash_base+len(image)
    symbols = {parts[2]:int(parts[0],16) for line in (out/(NAME+'.symbols.txt')).read_text().splitlines()
               if len(parts:=line.split())==3}
    results, = [v for k,v in symbols.items() if k.endswith('_$$_RESULTS')]
    asm = (out/(NAME+'.disasm.txt')).read_text()
    entries,sites = {},{}
    for label in ('Drive',*HEADERS):
        symbol, = [k for k in symbols if '_$$_'+label.upper()+'$' in k]
        entries[symbols[symbol]] = label
        if label == 'Drive':
            caller = asm.split('<'+symbol+'>:\n',1)[1].split('\n\n',1)[0]
        else:
            site, = re.findall(r'(?m)^\s*(\w+):.*\bbl(?:\.w)?\s+\w+ <'+re.escape(symbol)+'>',caller)
            sites[label] = int(site,16)
    # At Across the record tail occupies [sp]. The two narrow arguments
    # immediately follow it and must use complete words for explicit C EABI.
    before = caller.split('_$$_ACROSS$',1)[0]
    stores = {offset:op for op,offset in re.findall(
        r'\b(strh?)(?:\.w)?\s+\w+, \[sp, #(4|8)\]',before)}
    assert set(stores)=={'4','8'}, stores
    config = machine(target)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for addr,size in config['regions']:
        cpu.mem_map(addr,size)
    for addr,size in config['ramRegions']:
        cpu.mem_write(addr,b'\xa5'*size)
    cpu.mem_write(target.flash_base,image)
    cpu.reg_write(arm.UC_ARM_REG_SP,initial)
    cpu.reg_write(arm.UC_ARM_REG_XPSR,1 << 24)
    saved = [getattr(arm,'UC_ARM_REG_R'+str(i)) for i in range(4,12)]
    incoming = (arm.UC_ARM_REG_R0,arm.UC_ARM_REG_R1,arm.UC_ARM_REG_R2,arm.UC_ARM_REG_R3)
    expected_values, wanted = expected()
    calls, active, finished, returns, drives = [], [], [], [], []
    sp8 = {label:set() for label in entries.values()}
    def check(uc,pc,width,user):
        sp = uc.reg_read(arm.UC_ARM_REG_SP)
        label = entries.get(pc)
        if label:
            sp8[label].add(sp%8)
            if label == 'Drive':
                assert len(calls)==2*len(drives)
                drives.append(tuple(uc.reg_read(r) for r in incoming)+struct.unpack('<II',uc.mem_read(sp,8)))
                return
            resume = uc.reg_read(arm.UC_ARM_REG_LR)&~1
            assert not active and resume==sites[label]+4
            assert wanted[len(calls)][0]==label
            active.append((resume,sp,*(uc.reg_read(r) for r in saved)))
            regs = tuple(uc.reg_read(r) for r in incoming)
            slots = struct.unpack('<5I',uc.mem_read(sp,20))
            calls.append(regs+slots)
        else:
            assert active.pop() == (pc,sp,*(uc.reg_read(r) for r in saved))
            returns.append(uc.reg_read(arm.UC_ARM_REG_R0))

    def watch(uc,action,addr,size,value,user):
        if addr==results+4*len(expected_values) and size==4 and value==MARKER:
            finished.append(True)
            uc.emu_stop()

    for address in [*entries,*(v+4 for v in sites.values())]:
        cpu.hook_add(UC_HOOK_CODE,check,begin=address,end=address)
    cpu.hook_add(UC_HOOK_MEM_WRITE,watch)
    cpu.emu_start(reset,0,count=2000000)
    assert finished==[True] and not active and len(calls)==len(returns)==len(wanted)
    actual = struct.unpack('<%dI'%len(expected_values),cpu.mem_read(results,4*len(expected_values)))
    mismatch = [(i,v,w) for i,(v,w) in enumerate(zip(actual,expected_values,strict=True)) if v!=w]
    assert not mismatch, (out,mismatch[:6])
    assert len(drives)==len(samples())
    full_word_differences = dict(DriveWord=0,AcrossSmallInt=0,AcrossWord=0)
    for i, (observed, args) in enumerate(zip(drives,samples(),strict=True)):
        token,tag,delta,flag,last = args
        full_word_differences['DriveWord'] += observed[4]!=flag
        assert (*observed[:4],observed[4]&65535,observed[5]) == (
            i*STRIDE,token,tag,delta&MASK,flag,last&MASK)
    for i,(observed,requested) in enumerate(zip(calls,wanted,strict=True)):
        label,base,args,raw = requested
        tag,delta,flag,token,last = args
        # Construct three independent little-endian words for the record.
        packed = struct.unpack('<3I',struct.pack('<IHBBI',*raw))
        if label == 'Across':
            full_word_differences['AcrossSmallInt'] += observed[5]!=(delta&MASK)
            full_word_differences['AcrossWord'] += observed[6]!=flag
            decoded = (*observed[:5],observed[5]&65535,observed[6]&65535,*observed[7:])
            assert decoded == (base,tag,*packed,delta&65535,flag,token,last&MASK), (out,i,observed)
        else:
            assert observed == (base,tag,delta&MASK,flag,token,last&MASK,*packed), (out,i,observed)
        assert returns[i] == expected_values[base+STRIDE//2-1]
    if out.name=='eabi':
        assert all(v=={0} for v in sp8.values()), sp8
        if convention=='cdecl':
            assert not any(full_word_differences.values()), full_word_differences
            assert set(stores.values())=={'str'}, stores
    return dict(binSha256=sha(out/(NAME+'.bin')),disassemblySha256=sha(out/(NAME+'.disasm.txt')),
                imageBytes=len(image), acrossStores=stores, callSites={k:hex(v) for k,v in sites.items()},
                entry={v:hex(k) for k,v in entries.items()}, spMod8={k:sorted(v) for k,v in sp8.items()},
                fullWordDifferences=full_word_differences, drives=len(drives), calls=len(calls),
                argumentChecks=6*len(drives)+7*len(calls), recordWordChecks=3*len(calls),
                returnChecks=len(returns), savedRegisterChecks=8*len(returns), stackRestores=len(returns),
                resultChecks=len(actual), inputWords=dict(Drive=drives,Across=calls[::2],Beyond=calls[1::2]))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    engine = engine_info()
    rows, runtimes = [], {}
    inputs = [Path(__file__).resolve(), COMPILER, ROOT/'tests/compare_targets.py',
              ROOT/'tests/emulator_version.py', ROOT/'upstream.lock.json']
    for convention in ('cdecl','pascal'):
        work = WORK/convention
        work.mkdir(parents=True,exist_ok=True)
        source = work/(NAME+'.mpas')
        data = source_bytes()
        if convention=='cdecl':
            data, edits = re.subn(rb'(\)(?::DWord)?;)\r\nbegin',rb'\1 cdecl;\r\nbegin',data)
            assert edits==2
            data = data.replace(b'N:LongInt);\r\nvar',b'N:LongInt); cdecl;\r\nvar')
            assert data.count(b' cdecl;')==3
        source.write_bytes(data)
        inputs.append(source)
        for name in TARGETS:
            target = get_target(name)
            for profile in ('debug','release'):
                dest = work/name/profile
                base = dest/'default'
                apc.build(source, [], base, profile, target=name)
                info = json.loads((base/'build-result.json').read_bytes())
                assert info['compilerSha256']==sha(COMPILER) and info['rtlProfile']=='compact'
                fp = explicit_eabi(base,dest/'eabi',target,info,runtimes)
                assert fp != info['rtlFingerprint']
                generated = base/'generated'/(NAME+'.pas')
                assert generated.read_bytes().count(b' cdecl;')==(3 if convention=='cdecl' else 0)
                for mode in ('default','eabi'):
                    result = observe(dest/mode,target,convention)
                    if mode=='default':
                        assert result['binSha256']==info['sha256']
                    rows.append(dict(target=name,profile=profile,abi=mode,convention=convention,
                                     rtlFingerprint=fp if mode=='eabi' else info['rtlFingerprint'],
                                     fpu=info['fpu'],optimizer=info['optimizationFlags'],
                                     generatedSha256=sha(generated),**result))
                    print(name,profile,convention,mode,result['spMod8'],result['fullWordDifferences'],flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():sha(p) for p in inputs},hardwareTested=False,
                  engineSha256=engine['dllSha256'],
                  privateRtl={m['fingerprint']:dict(inputs=m['inputs'],artifacts=m['artifacts'])
                              for _,m in runtimes.values()},
                  samples=samples(),expected=expected()[0],rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
