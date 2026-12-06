"""Run integration tests with the installed VS Code in a separate test profile."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

EXT=Path(__file__).resolve().parents[1]
ROOT=EXT.parent
TEST=ROOT/'tmp/vscode-extension-test'
CODE=Path(os.environ['LOCALAPPDATA'])/'Programs/Microsoft VS Code/Code.exe'
installed=Path.home()/'.vscode/extensions'
dest=TEST/'extensions'; dest.mkdir(parents=True,exist_ok=True)
for prefix in ['marus25.cortex-debug','mcu-debug.debug-tracker-vscode','mcu-debug.memory-view',
               'mcu-debug.peripheral-viewer','mcu-debug.rtos-views']:
    # Prefer the registered extension location, so obsolete versions are not selected.
    import json
    registrations=json.loads((installed/'extensions.json').read_text())
    entry=next(x for x in registrations if x['identifier']['id']==prefix)
    source=installed/entry['relativeLocation']
    if not (dest/source.name).exists(): shutil.copytree(source,dest/source.name)
env=os.environ.copy()
for key in ('ELECTRON_RUN_AS_NODE','VSCODE_IPC_HOOK_CLI'): env.pop(key,None)
args=[str(CODE),'--new-window','--verbose','--user-data-dir',str(TEST/'profile'),
      '--extensions-dir',str(dest),'--extensionDevelopmentPath='+str(EXT),
      '--extensionTestsPath='+str(EXT/('test/hardware.js' if '--hardware' in sys.argv else 'test/integration.js')),'--disable-workspace-trust',
      '--skip-welcome','--skip-release-notes',str(ROOT)]
with (TEST/'launch.log').open('w',encoding='utf-8') as log:
    child=subprocess.Popen(args,env=env,stdout=log,stderr=subprocess.STDOUT)
    print('Extension Host test PID:',child.pid,flush=True)
    try: result=child.wait(timeout=55)
    except subprocess.TimeoutExpired:
        print('Test still running; see tmp/vscode-extension-test/launch.log')
        sys.exit(2)
print('VS Code test exit:',result)
report=ROOT/('reports/vscode-hardware-tests.json' if '--hardware' in sys.argv else 'reports/vscode-extension-tests.json')
if report.exists(): print(report.read_text())
sys.exit(result)
