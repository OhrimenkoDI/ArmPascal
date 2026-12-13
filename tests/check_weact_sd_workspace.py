"""Exercise the actual Notepad++ workspace widgets without an editor or ST-Link."""
import hashlib
import json
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'notepadpp-arm-pascal'))
import mini_h743
import workspace
from bridge import Editor
from project import load


def verify_workspace(example, work, clocks, *, use_launcher=False):
    def output(path, config, profile):
        return work/config['target']/profile

    if not __debug__:
        raise RuntimeError('Assertions required')
    source = mini_h743.EXAMPLES/example/'arm-pascal/main.pp'
    assert source in mini_h743.example_sources()
    root = tk.Tk()
    root.withdraw()
    results = []
    try:
        # Restrict registration to the two existing manifests and keep builds isolated.
        with patch.object(mini_h743,'example_sources',return_value=[source]), \
             patch.object(workspace.weact_core,'register_examples',return_value=[]), \
             patch.object(workspace,'output_dir',workspace.output_dir if use_launcher else output), \
             patch.object(workspace,'flash',side_effect=AssertionError('No programming')), \
             patch('project.save',side_effect=AssertionError('No manifest changes')):
            app = workspace.Workspace(root,Editor(0))
            for target in ('STM32H743VI','STM32H750VB'):
                app.open_mini()
                picker, = [w for w in root.winfo_children() if isinstance(w,tk.Toplevel)]
                controls = picker.winfo_children()
                listing, = [w for w in controls if isinstance(w,tk.Listbox)]
                label = target+' / '+example
                labels = listing.get(0,'end')
                assert labels.count(label) == 1, labels
                listing.selection_clear(0,'end')
                listing.selection_set(labels.index(label))
                next(w for w in controls if isinstance(w,ttk.Button) and w['text']=='Open').invoke()
                cfg = load(app.project)
                assert cfg['target'] == target and app.project_for_source(source) == app.project
                dialog = workspace.ProjectDialog(app,False)
                clock = dialog.clock_summary.get()
                assert all(s in clock for s in clocks), clock
                assert '0x08000000' in dialog.flash_summary.get()
                assert dialog.fields['variant'].get() == example
                dialog.destroy()
                for profile in ('debug','release'):
                    app.profile.set(profile)
                    folder = output(app.project,cfg,profile)
                    start = time.time_ns()
                    app.start('build')
                    assert app.busy
                    end = time.monotonic()+40
                    while app.busy and time.monotonic()<end:
                        root.update()
                        time.sleep(.02)
                    marker = folder/'build-result.json'
                    assert not app.busy and marker.exists() and marker.stat().st_mtime_ns >= start, app.output.get('1.0','end')
                    result = json.loads(marker.read_bytes())
                    assert result['status']=='passed' and result['target']==target and result['profile']==profile
                    assert 'arm_pascal.elf' in app.output.get('1.0','end')
                    digest = hashlib.sha256((folder/'arm_pascal.bin').read_bytes()).hexdigest()
                    assert result['sha256'] == digest
                    results.append(dict(target=target,profile=profile,clock=clock,binSha256=digest))
                    print(label,profile,digest)
    finally:
        root.update_idletasks()
        # The next test creates a fresh interpreter. A queued Workspace.poll
        # must not fire once its Python command has been deleted.
        for timer in root.tk.splitlist(root.tk.call('after','info')):
            root.after_cancel(timer)
        root.destroy()
    (work/'verified.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())
    return results


if __name__ == '__main__':
    verify_workspace('04-SD_Test', ROOT/'build/weact-sd-workspace',
                     ('HSI 64','PLL1Q 48','HSI48','read-only'))
