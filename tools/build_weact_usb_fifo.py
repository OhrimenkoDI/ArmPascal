"""Build the WeAct MSC examples with an isolated, word-wide FS transmit path."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import build_mini_h743_pascal as mini

WORK = mini.ROOT/'build/weact-usb-fifo'
SOURCE = 'stm32h7_usb_fs.pas'
EXPECTED = 'd89ed8bb99155d32692f2060fc6044bd30290121efa804aa13ce09ac097deaef'
EXAMPLES = ('04-SD_Test','06-SPIFlash_Test')
ANCHOR = '  Fifo := RxFifo + LongWord(Endpoint)*$1000;\n'
FAST = """  { Aligned full packets on little-endian Cortex-M7. Each write must
    target the same FIFO port. Keep short/unaligned packets byte-safe. }
  if (Count = 64) and ((PtrUInt(Data) and 3) = 0) then
  begin
    for Index := 0 to 15 do
      WRITE_REG(Fifo, PLongWord(Data)[Index]);
    Exit(True);
  end;
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare():
    """Copy the local Pascal HAL and change only the verified USB unit."""
    source = mini.STM32CUBE/SOURCE
    if sha(source)!=EXPECTED:
        raise ValueError(f'Check the updated USB_Send implementation before adapting {source}')
    raw = source.read_bytes()
    text = raw.decode('ascii').replace('\r\n','\n')
    if text.count(ANCHOR)!=1:
        raise ValueError('USB FIFO entry point changed')
    patched = text.replace(ANCHOR,ANCHOR+FAST)
    copy = WORK/'hal'
    copy.mkdir(exist_ok=True,parents=True)
    inputs = {}
    for p in mini.STM32CUBE.iterdir():
        if p.suffix.lower() not in ('.pas','.inc','.pp') or not p.is_file():
            continue
        data = p.read_bytes()
        inputs[p.name] = hashlib.sha256(data).hexdigest()
        if p.name==SOURCE:
            if data!=raw or inputs[p.name]!=EXPECTED:
                raise RuntimeError('HAL changed during copy')
            data = patched.replace('\n','\r\n').encode('ascii')
        dest = copy/p.name
        if dest.is_symlink() or dest.resolve().parent!=copy.resolve():
            raise ValueError(dest)
        dest.write_bytes(data)
    if sha(source)!=EXPECTED:
        raise RuntimeError('HAL changed during copy')
    rel = source.relative_to(mini.ROOT).as_posix()
    diff = difflib.unified_diff(text.splitlines(True),patched.splitlines(True),
                                fromfile='a/'+rel,tofile='b/'+rel)
    (WORK/'usb-fifo.patch').write_bytes(''.join(diff).encode('ascii'))
    meta = dict(origin=rel,inputs=inputs,patched=sha(copy/SOURCE))
    (WORK/'sources.json').write_bytes((json.dumps(meta,indent=2)+'\n').encode())
    return copy


def build(hal,example,target,profile,output=None):
    if example not in EXAMPLES:
        raise ValueError(example)
    saved = mini.UNIT_PATHS
    try:
        mini.UNIT_PATHS = (hal,*saved[1:])
        out = output or WORK/example/target/profile
        mini.build(example,example,profile,out,target=target)
        result = json.loads((out/'build-result.json').read_bytes())
        if result['sha256']!=sha(out/'arm_pascal.bin') or result['status']!='passed':
            raise RuntimeError('Invalid native image')
        return out
    finally:
        mini.UNIT_PATHS = saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('example',choices=EXAMPLES)
    parser.add_argument('--target',choices=mini.H7_TARGETS,default='STM32H743VI')
    parser.add_argument('--profile',choices=('debug','release'),default='release')
    parser.add_argument('--variant',choices=EXAMPLES)
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    if args.variant and args.variant!=args.example:
        parser.error('Variant does not match the requested example')
    if args.output is not None:
        args.output = args.output.resolve()
        parent = (WORK/'workspace'/args.example/args.target).resolve()
        if args.output.parent!=parent or not parent.is_relative_to(WORK.resolve()):
            parser.error('Expected an isolated Workspace output directory')
    WORK.mkdir(exist_ok=True,parents=True)
    with mini.backend().project_lock(WORK):
        print(build(prepare(),args.example,args.target,args.profile,args.output))


if __name__=='__main__':
    main()
