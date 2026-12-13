"""Opt-in Workspace for the isolated WeAct USB FIFO builds. No plugin install."""
from contextlib import contextmanager
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'notepadpp-arm-pascal'))
import workspace
import mini_h743
from build_weact_usb_fifo import EXAMPLES, WORK

BUILDER = ROOT/'tools/build_weact_usb_fifo.py'


def selected(path,config):
    return 'miniH743' in config and path.parent.name in EXAMPLES


@contextmanager
def fifo_workspace():
    """Route only the two MSC examples for the lifetime of this process."""
    default_command = mini_h743.command
    default_output = workspace.output_dir

    def command(path,config,profile,output):
        args = default_command(path,config,profile,output)
        if selected(path,config):
            if Path(args[2])!=mini_h743.BUILDER or args[3]!=path.parent.name:
                raise RuntimeError('Unexpected MiniH7 build command')
            args[2] = str(BUILDER)
        return args

    def output_dir(path,config,profile):
        if selected(path,config):
            return WORK/'workspace'/path.parent.name/config['target']/profile
        return default_output(path,config,profile)

    try:
        mini_h743.command = command
        workspace.output_dir = output_dir
        yield
    finally:
        workspace.output_dir = default_output
        mini_h743.command = default_command


if __name__=='__main__':
    with fifo_workspace():
        workspace.main()
