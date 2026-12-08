"""Run integration tests with the installed VS Code in a separate test profile."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

EXT=Path(__file__).resolve().parents[1]
ROOT=EXT.parent
if '--statistics' in sys.argv and '--hardware' in sys.argv:
    sys.exit('Choose one integration suite.')
suite = 'statisticsComparison' if '--statistics' in sys.argv else 'hardware' if '--hardware' in sys.argv else 'integration'
TEST=ROOT/('tmp/vscode-statistics-comparison-test' if suite == 'statisticsComparison' else 'tmp/vscode-extension-test')
CODE=Path(os.environ.get('ARM_PASCAL_VSCODE_TEST_EXE') or
          Path(os.environ['LOCALAPPDATA'])/'Programs/Microsoft VS Code/Code.exe')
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
      '--extensionTestsPath='+str(EXT/'test'/f'{suite}.js'),'--disable-workspace-trust',
      '--skip-welcome','--skip-release-notes',str(ROOT)]
with (TEST/'launch.log').open('w',encoding='utf-8') as log:
    child=subprocess.Popen(args,env=env,stdout=log,stderr=subprocess.STDOUT)
    print('Extension Host test PID:',child.pid,flush=True)
    try: result=child.wait(timeout=55)
    except subprocess.TimeoutExpired:
        print(f'Test still running; see {TEST / "launch.log"}')
        sys.exit(2)
print('VS Code test exit:',result)
reports = {'statisticsComparison':'vscode-build-comparison-tests.json',
           'hardware':'vscode-hardware-tests.json', 'integration':'vscode-extension-tests.json'}
report=ROOT/'reports'/reports[suite]
if report.exists(): print(report.read_text())
sys.exit(result)
