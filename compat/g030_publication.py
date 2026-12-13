"""Isolate the G030 backend's unconditional publication from APC consumers."""
from contextlib import contextmanager
import re


@contextmanager
def _private_output(output):
    # Keep DWARF compilation paths stable. The parent is locked by APC.
    stage = output / '.g0-stage'
    try:
        stage.mkdir()
    except FileExistsError as exc:
        raise FileExistsError(f'BUILD002: Existing G030 workspace left untouched: {stage}') from exc
    try:
        yield stage
    finally:
        # G030 produces only flat files. Do not recurse into unexpected directories.
        for path in list(stage.iterdir()):
            path.unlink()
        stage.rmdir()


@contextmanager
def _stage_commands(backend, stage, compiler):
    # FPC 3.2.2 passes absolute output paths to its embedded objcopy
    # without quoting. The backend already runs inside the private stage.
    if compiler is None or not any(c.isspace() for c in str(stage)):
        yield
        return
    original = backend.checked

    def checked(args, cwd, log=None):
        if args[0]==compiler:
            expected = '-FE'+str(stage)
            if cwd!=stage or args.count(expected)!=1:
                raise ValueError('BUILD002: Unexpected G030 compiler output directory')
            args = ['-FE.' if arg==expected else arg for arg in args]
        return original(args, cwd, log)

    # APC creates a private backend module per build.
    backend.checked = checked
    try:
        yield
    finally:
        backend.checked = original


class G030Backend:
    """The legacy backend returns a report but also writes it before APC checks."""

    def __init__(self, backend):
        self.backend = backend

    def build(self, cfg, profile):
        output = cfg['output']
        name = cfg['name']
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
            raise ValueError('BUILD001: Invalid G030 output name')
        images = [name + ext for ext in ('.elf', '.bin', '.hex')]
        files = [name + '.symbols.txt', name + '.disasm.txt', *images]
        with _private_output(output) as stage:
            # Match the backend's stale-image policy when the next compilation fails.
            for filename in images:
                (output / filename).unlink(missing_ok=True)
            try:
                with _stage_commands(self.backend, stage, cfg.get('compiler')):
                    result = self.backend.build(dict(cfg, output=stage), profile)
            finally:
                # Compiler diagnostics are useful even when there is no image.
                log = stage / 'build.log'
                if log.is_file():
                    log.replace(output / log.name)
            if (result.get('status') != 'passed' or result.get('elf') != str(stage / images[0])
                    or not all((stage / filename).is_file() for filename in files)):
                raise ValueError('BUILD001: Incomplete G030 backend output')
            # Keep the existing public layout and leave the backend's JSON private.
            for path in list(stage.iterdir()):
                if path.suffix in ('.o', '.ppu') and path.is_file():
                    path.replace(output / path.name)
            for filename in files:
                (stage / filename).replace(output / filename)
            return dict(result, elf=str(output / images[0]))
