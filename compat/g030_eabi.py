"""Bind the private STM32G030F6 compiler and RTL to one APC build."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT/'fpc-arm/build_embedded_rtl.py'


class EabiBuild:
    def __init__(self, selection, target, profile, output, backend):
        if target != 'STM32G030F6' or profile != 'compact':
            raise ValueError('ABI001: --g030-eabi requires STM32G030F6 and compact RTL')
        self.compiler, self.units = (Path(p).resolve() for p in selection)
        if (self.compiler.is_relative_to(output) or self.units.is_relative_to(output)
                or output.is_relative_to(self.units)):
            raise ValueError('ABI001: keep the EABI toolchain outside the build output')
        self.gnu = Path(backend.tools({'root':ROOT})['armGnuBin']).resolve()
        self.verify()
        self.run = backend.checked
        self.compiled = []

    def verify(self):
        cmd = [sys.executable,'-I','-S','-B',SCRIPT,'--target','STM32G030F6',
               '--compiler',self.compiler,'--verify',self.units,'--gnu-bin',self.gnu]
        try:
            proc = subprocess.run(cmd,capture_output=True,text=True,timeout=90)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('ABI002: timed out verifying compact EABI RTL') from exc
        if proc.returncode or proc.stdout.strip()!=str(self.units):
            raise ValueError('ABI002: '+(proc.stderr.strip() or 'unexpected RTL location'))

    def checked(self, args, cwd, log=None):
        """Pass explicit options to both compiler invocations of the G030 backend."""
        if args[0]==self.compiler:
            if (args.count('-CpARMV6M')!=1 or '-Fu'+str(self.units) not in args or
                    '-FD'+str(self.gnu) not in args or any(str(a).startswith(('-Ca','-Cf')) for a in args)):
                raise ValueError('ABI003: unexpected G030 compiler options')
            i = args.index('-CpARMV6M')+1
            args = [*args[:i],'-CaEABI','-CfSOFT',*args[i:]]
            self.compiled.append(Path(args[-1]))
        return self.run(args,cwd,log)

    def finish(self, cfg):
        if self.compiled != [cfg['board']/'stm32g030.pp',cfg['source']]:
            raise ValueError('ABI003: expected both board and program with explicit EABI')
        self.verify()
        return dict(abi='EABI',abiFlags=['-CaEABI','-CfSOFT'],rtlDirectory=str(self.units))
