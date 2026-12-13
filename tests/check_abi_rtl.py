"""SD21: link with the generated EABI config and execute heap and stack checks."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import re
import runpy
import struct
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT/'fpc-arm/build_embedded_rtl.py'
rtl = runpy.run_path(str(SCRIPT))
sha = rtl['sha']
sys.path.insert(0,str(ROOT/'tmp/testdeps'))
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
from unicorn import arm_const as arm
from emulator_version import engine_info

SOURCE = """program EabiHeap;
{$mode objfpc}{$H+}
uses HeapMgr;
type PCell = ^Word;
var Results:array[0..6] of LongWord;
    Cell:PCell;
    Data:AnsiString;
    N:LongInt;
function Inspect(A,B,C,D:LongWord; E:SmallInt; F:Word; var V:Word):LongWord; cdecl;
begin
  V:=V xor $55AA;
  Result:=(A+B+C+D) xor LongWord(E) xor LongWord(F) xor V;
end;
begin
  GetMem(Cell,SizeOf(Word));
  Cell^:=$1234;
  Results[0]:=PtrUInt(Cell);
  SetLength(Data,17);
  for N:=1 to Length(Data) do Data[N]:=Chr(N+32);
  Results[1]:=Length(Data);
  Results[2]:=Ord(Data[17]);
  Results[3]:=Inspect(11,22,33,44,-257,65534,Cell^);
  Results[4]:=Cell^;
  FreeMem(Cell);
  Data:='';
  Results[5]:=Length(Data);
  Results[6]:=$51C0FFEE;
  while True do;
end.
"""


def link(exe,units,work,target,profile,gnu):
    from compat.armbuild import board_sources, optimization_flags
    out = work/target.name/profile
    out.mkdir(parents=True)
    assembly,unit = board_sources(target)
    for name,text in (('startup.s',assembly),(target.unit+'.pp',unit),('EabiHeap.pas',SOURCE)):
        (out/name).write_bytes(text.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
    commands = []
    def run(*cmd):
        commands.append(list(map(str,cmd)))
        result = subprocess.run(cmd,cwd=out,capture_output=True,text=True,timeout=60)
        if result.returncode:
            raise RuntimeError(result.stdout+result.stderr)
        return result.stdout
    run(gnu/'arm-none-eabi-as.exe','-mcpu='+target.cpu,'-mthumb','-o','startup.o','startup.s')
    common = [exe,*json.loads((units/'compiler-args.json').read_bytes()),*optimization_flags(target.name,profile),
              '-CX','-XX','-g','-gw2','-Fu'+str(out),'-Fo'+str(out),'-FU'+str(out),'-FE'+str(out)]
    run(*common,'-B','-Ur',target.unit+'.pp')
    run(*common,'-B','-Wp'+target.linker_device,'-oEabiHeap','EabiHeap.pas')
    run(gnu/'arm-none-eabi-objcopy.exe','-O','binary','EabiHeap.elf','image.bin')
    for tool,flag,name in [('nm','-n','symbols.txt'),('objdump','-d','disasm.txt')]:
        (out/name).write_text(run(gnu/('arm-none-eabi-'+tool+'.exe'),flag,'EabiHeap.elf'))
    (out/'commands.json').write_text(json.dumps(commands,indent=2))
    return out


def execute(target,out):
    image = (out/'image.bin').read_bytes()
    initial,reset = struct.unpack_from('<II',image)
    assert initial==target.stack_top and target.flash_base<=reset<target.flash_base+len(image)
    syms = {fields[2]:int(fields[0],16) for line in (out/'symbols.txt').read_text().splitlines()
            if len(fields:=line.split())==3}
    results, = [v for k,v in syms.items() if k.endswith('_$$_RESULTS')]
    inspect, = [k for k in syms if '_$$_INSPECT$' in k]
    asm = (out/'disasm.txt').read_text()
    site, = re.findall(r'(?m)^\s*(\w+):.*\bbl(?:\.w)?\s+\w+ <'+re.escape(inspect)+'>',asm)
    assert 'HEAPMGR' in asm and 'SETLENGTH' in asm.upper()
    model = {'cortex-m0plus':'M0','cortex-m3':'M3','cortex-m4':'M4','cortex-m7':'M7'}[target.cpu]
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(getattr(arm,'UC_CPU_ARM_CORTEX_'+model))
    cpu.mem_map(target.flash_base,target.flash_bytes)
    cpu.mem_map(target.ram_base,target.ram_bytes)
    cpu.mem_map(0xE000E000,0x2000)
    cpu.mem_write(target.ram_base,b'\xa5'*target.ram_bytes)
    cpu.mem_write(target.flash_base,image)
    cpu.reg_write(arm.UC_ARM_REG_SP,initial)
    cpu.reg_write(arm.UC_ARM_REG_XPSR,1<<24)
    calls,done = [],[]
    rt = {}
    for prefix in ('HEAPMGR_$$_SYSGETMEM$', 'HEAPMGR_$$_SYSFREEMEM$', 'FPC_ANSISTR_SETLENGTH'):
        address, = [v for k,v in syms.items() if k.startswith(prefix)]
        rt[prefix] = []
        def record(uc,pc,width,user):
            user.append(uc.reg_read(arm.UC_ARM_REG_SP))
        cpu.hook_add(UC_HOOK_CODE,record,user_data=rt[prefix],begin=address,end=address)
    def entry(uc,pc,width,user):
        sp = uc.reg_read(arm.UC_ARM_REG_SP)
        assert sp%8==0 and (uc.reg_read(arm.UC_ARM_REG_LR)&~1)==int(site,16)+4
        args = [uc.reg_read(getattr(arm,'UC_ARM_REG_R'+str(i))) for i in range(4)]
        assert args==[11,22,33,44]
        e,f,p = struct.unpack('<3I',uc.mem_read(sp,12))
        assert (e,f)==(0xFFFFFEFF,65534) and target.ram_base<=p<sp
        assert uc.mem_read(p,2)==b'\x34\x12'
        calls.append([sp,*args,e,f,p])
    def watch(uc,access,addr,size,value,user):
        if addr==results+24 and size==4 and value==0x51C0FFEE:
            done.append(True)
            uc.emu_stop()
    cpu.hook_add(UC_HOOK_CODE,entry,begin=syms[inspect],end=syms[inspect])
    cpu.hook_add(UC_HOOK_MEM_WRITE,watch)
    cpu.emu_start(reset,0,count=2000000)
    assert done==[True] and len(calls)==1, (target.name,out,calls,hex(cpu.reg_read(arm.UC_ARM_REG_PC)))
    values = struct.unpack('<6I',cpu.mem_read(results,24))
    assert values==(calls[0][-1],17,49,110^0xFFFFFEFF^65534^0x479E,0x479E,0),values
    assert all(rt.values()) and all(sp%8==0 for visits in rt.values() for sp in visits), rt
    return dict(target=target.name,rtlEntrySp=rt,profile=out.name,bytes=len(image),reset=hex(reset),sp=initial,
                callSite='0x'+site,spAndArguments=calls[0],results=values,binSha256=sha(out/'image.bin'),
                disassemblySha256=sha(out/'disasm.txt'))


def setup(work):
    rtl['export'](ROOT,rtl['REVISION'],['compat'],work)
    sys.path.insert(0,str(work))



def cli(exe,target,*options,fail=None):
    cmd = [sys.executable,'-I','-S','-B',SCRIPT,'--compiler',exe,'--target',target,*options]
    result = subprocess.run(cmd,capture_output=True,text=True,timeout=120)
    if fail:
        assert result.returncode==1 and not result.stdout and fail in result.stderr,result
        return fail
    if result.returncode:
        raise RuntimeError(result.stderr)
    output, = result.stdout.splitlines()
    return Path(output)


def main():
    if not __debug__:
        raise SystemExit('Run Python with assertions enabled.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',required=True,type=Path)
    exe = parser.parse_args().compiler.resolve()
    rtl['OUT'].mkdir(parents=True,exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='check-',dir=rtl['OUT']))
    print(work,flush=True)
    setup(work)
    from compat.compiler_identity import identify
    from compat.targets import get_target
    gnu = rtl['gnu_tools'](None)
    info = dict(compilerSha256=sha(exe),builderSha256=sha(SCRIPT),testSha256=sha(Path(__file__)),
                engineSha256=engine_info()['dllSha256'],hardwareTested=False,units={},images=[])
    cc,rc = 'STM32F401CC','STM32F401RC'
    folders = {}
    for name in (cc,rc,'STM32F103RB','STM32F767ZI','STM32H743VI','STM32G030F6'):
        units = cli(exe,name)
        folders[name] = units
        target = get_target(name)
        target = replace(target,fpu=target.hardware_fpu)
        manifest = json.loads((units/'rtl-result.json').read_bytes())
        key = identify(exe,units,target.arch,target.fpu)['rtlFingerprint']
        assert all(cmd.count('-CaEABI')==1 for cmd in manifest['commands'])
        assert cli(exe,name,'--verify',units)==units
        info['units'][name]=dict(fingerprint=key,inputs=manifest['inputs'],artifacts=manifest['artifacts'])
        for profile in ('debug','release'):
            out = link(exe,units,work,target,profile,gnu)
            row = execute(target,out)
            print(name,profile,row['bytes'],row['binSha256'][:12],flush=True)
            info['images'].append(row)
    assert cli(exe,rc,'--verify',folders[cc])==folders[cc]
    assert folders[cc]!=folders[rc]
    assert info['units'][cc]['fingerprint']==info['units'][rc]['fingerprint']
    for name in ('system.o','objpas.o','heapmgr.o'):
        assert sha(folders[cc]/name)==sha(folders[rc]/name)
    assert [r['binSha256'] for r in info['images'][:2]]==[r['binSha256'] for r in info['images'][2:4]]
    soft = cli(exe,cc,'--fpu','soft')
    assert cli(exe,rc,'--fpu','soft','--verify',soft)==soft
    for profile in ('debug','release'):
        out = link(exe,soft,work/'soft',get_target(cc),profile,gnu)
        row = execute(get_target(cc),out)
        print(cc,'soft',profile,row['bytes'],flush=True)
        info.setdefault('softImages',[]).append(row)
    soft_info = json.loads((soft/'rtl-result.json').read_bytes())
    info['softFingerprint'] = soft_info['fingerprint']
    assert info['softFingerprint']!=info['units'][cc]['fingerprint']
    failures = [
        cli(exe,'STM32G030F6','--verify',folders[cc],fail='RTL compiler, ABI, architecture or FPU mismatch'),
        cli(exe,'NotATarget',fail='TARGET001'),
        cli(exe,'STM32F103RB','--fpu','hardware',fail='TARGET003'),
        cli(exe,cc,'--verify',soft,fail='RTL compiler, ABI, architecture or FPU mismatch'),
        cli(exe,'STM32F103RB','--verify',folders[cc],fail='RTL compiler, ABI, architecture or FPU mismatch'),
        cli(exe,cc,'--gnu-bin',work,fail='Missing ARM assembler')]
    fake = work/'ppcrossarm.exe'
    shutil.copyfile(exe.with_name('build.json'),work/'build.json')
    stale = json.loads((work/'build.json').read_bytes())
    del stale['patchSha256']['fpc-arm/embedded-thumb-frame.patch']
    (work/'build.json').write_text(json.dumps(stale))
    shutil.copyfile(exe,fake)
    failures.append(cli(fake,'STM32G030F6',fail='Compiler source or patch mismatch'))
    fake.write_bytes(b'wrong input')
    failures.append(cli(fake,cc,fail='Compiler SHA-256 mismatch'))
    # Only corrupt copies inside this test's fresh directory.
    copy = work/'bad-units'
    shutil.copytree(folders[cc],copy)
    cfg = copy/'compiler-args.json'
    original = json.loads(cfg.read_bytes())
    original[-1] = '-Fu'+str(copy)
    cfg.write_bytes((json.dumps(original,indent=2)+'\n').encode())
    assert cli(exe,cc,'--verify',copy)==copy
    # Only unrelated documentation may sit next to the generated units.
    (copy/'notes.txt').write_text('test')
    assert cli(exe,cc,'--verify',copy)==copy
    for name in ('oldnumbers.pp','Math.PAS','Legacy.P','old.PPU','prior.o','leftover.a'):
        with tempfile.TemporaryDirectory(dir=work) as folder:
            isolated = Path(folder)
            for artifact in (*rtl['ARTIFACTS'],'rtl-result.json'):
                shutil.copyfile(copy/artifact,isolated/artifact)
            moved = [*original[:-1],'-Fu'+str(isolated)]
            (isolated/cfg.name).write_bytes((json.dumps(moved,indent=2)+'\n').encode())
            (isolated/name).write_bytes(b'unit OldNumbers;\r\ninterface\r\nimplementation\r\nend.\r\n')
            failures.append(cli(exe,cc,'--verify',isolated,fail='Unexpected compiler input in RTL directory: '+name))
    marker = copy/'rtl-result.json'
    data = json.loads(marker.read_bytes())
    data['inputs']['abiFlag']='default'
    marker.write_text(json.dumps(data))
    failures.append(cli(exe,cc,'--verify',copy,fail='RTL compiler, ABI, architecture or FPU mismatch'))
    shutil.copyfile(folders[cc]/marker.name,marker)
    saved = cfg.read_bytes()
    cfg.write_bytes(saved.replace(b'-CaEABI',b'-CaDEFAULT'))
    failures.append(cli(exe,cc,'--verify',copy,fail='Modified or relocated compiler-args.json'))
    cfg.write_bytes(saved)
    (copy/'objpas.ppu').write_bytes(b'bad')
    failures.append(cli(exe,cc,'--verify',copy,fail='RTL artifact SHA-256 mismatch'))
    info['expectedFailures'] = failures
    report = work/'verified.json'
    report.write_bytes((json.dumps(info,indent=2)+'\n').encode())
    print(report)


if __name__ == '__main__':
    main()
