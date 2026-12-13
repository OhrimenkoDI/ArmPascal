"""Windows desktop workspace started by the Notepad++ plugin."""
import argparse
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from bridge import Editor
from debugger import DebugSession, cube_probes, cube_programmer, flash, mi_arg, probe_lock, tools
import mini_h743
import weact_core
from navigation import Navigator
from project import ROOT, TARGETS, build, diagnostic, find_project, load, native_project, output_dir, save, scaffold, swd_speed


class ClockTreeDialog(tk.Toplevel):
    sources = {'HSE crystal': 'hse', 'HSE external clock (bypass)': 'hse-bypass', 'HSI 64 MHz': 'hsi'}
    dividers = (1, 2, 4, 8, 16, 64, 128, 256, 512)
    bus_dividers = dividers[:5]

    def __init__(self, parent, options):
        super().__init__(parent)
        self.parent = parent
        self.title(f"{parent.config['target']} - Clock Configuration")
        self.transient(parent)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _: self.close())
        self.resizable(False, False)
        normalized, _, _ = mini_h743.clock_plan(options)
        self.fields = {}
        self.preview = tk.StringVar()
        self.registers = tk.StringVar()
        for column, (title, items) in enumerate((
            ('Oscillators and PLL1', (
                ('PLL1 source', 'source', tuple(self.sources)),
                ('HSE frequency (MHz)', 'hseMHz', ()),
                ('PLL1 input divisor M', 'pllM', ()),
                ('PLL1 multiplier N', 'pllN', ()),
                ('PLL1 SYSCLK output divisor P', 'pllP', ()),
            )),
            ('Bus prescalers', (
                ('D1 CPU / SYSCLK', 'cpuDivider', self.dividers),
                ('AHB / CPU', 'ahbDivider', self.dividers),
                ('APB1 / AHB', 'apb1Divider', self.bus_dividers),
                ('APB2 / AHB', 'apb2Divider', self.bus_dividers),
                ('APB3 / AHB', 'apb3Divider', self.bus_dividers),
                ('APB4 / AHB', 'apb4Divider', self.bus_dividers),
            )),
        )):
            group = ttk.LabelFrame(self, text=title, padding=8)
            group.grid(row=0, column=column, sticky='nsew', padx=8, pady=8)
            for row, (label, key, choices) in enumerate(items):
                initial = normalized[key]
                if key == 'source':
                    initial = next(caption for caption, code in self.sources.items() if code == initial)
                variable = tk.StringVar(value=initial)
                self.fields[key] = variable
                ttk.Label(group, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8), pady=4)
                if choices:
                    widget = ttk.Combobox(group, textvariable=variable, state='readonly',
                                          values=choices, width=25 if key == 'source' else 9)
                else:
                    widget = ttk.Entry(group, textvariable=variable, width=10)
                widget.grid(row=row, column=1, sticky='w')
                if key == 'hseMHz':
                    self.hse_input = widget
                variable.trace_add('write', self.refresh)
        result = ttk.LabelFrame(self, text='Calculated clocks (MHz)', padding=8)
        result.grid(row=1, column=0, columnspan=2, sticky='ew', padx=8, pady=(0, 8))
        ttk.Label(result, textvariable=self.preview, wraplength=600).pack(anchor='w')
        ttk.Label(result, textvariable=self.registers, font='TkFixedFont').pack(anchor='w')
        ttk.Label(self, text='SYSCLK uses PLL1 P · VOS1 · HSI 64 MHz stays on · RTC uses LSE 32.768 kHz').grid(
            row=2, column=0, columnspan=2, sticky='w', padx=8)
        buttons = ttk.Frame(self, padding=8)
        buttons.grid(row=3, column=0, columnspan=2, sticky='ew')
        ttk.Button(buttons, text='WeAct defaults', command=self.default).pack(side='left')
        self.apply_button = ttk.Button(buttons, text='Use clock tree', command=self.apply)
        self.apply_button.pack(side='right')
        ttk.Button(buttons, text='Cancel', command=self.close).pack(side='right', padx=6)
        self.normalized = normalized
        self.refresh()
        self.grab_set()

    def values(self):
        options = dict(self.normalized)
        for key, variable in self.fields.items():
            value = variable.get().strip()
            options[key] = self.sources[value] if key == 'source' else value if key == 'hseMHz' else int(value)
        return mini_h743.clock_plan(options)

    def refresh(self, *_):
        self.hse_input.configure(state='disabled' if self.fields['source'].get().startswith('HSI') else 'normal')
        try:
            _, registers, rates = self.values()
        except ValueError as exc:
            self.preview.set(str(exc))
            self.registers.set('')
            self.apply_button.configure(state='disabled')
            return
        self.preview.set('    '.join(f'{name} {float(rate/1_000_000):g}'
                                    for name, rate in zip(
                                        ('SYSCLK', 'CPU', 'AHB', 'APB1', 'APB2', 'APB3', 'APB4'), rates)))
        selection = registers['clockSource'] | (registers['clockPLL1M'] << 4)
        divr = ((registers['clockPLL1N'] - 1) | ((registers['clockPLL1P'] - 1) << 9) |
                ((registers['clockPLL1Q'] - 1) << 16) | ((registers['clockPLL1R'] - 1) << 24))
        dividers = (registers['clockCpuDivider'] | registers['clockAhbDivider'] | registers['clockApb3Divider'],
                    registers['clockApb1Divider'] | registers['clockApb2Divider'], registers['clockApb4Divider'])
        self.registers.set(f'PLLCKSELR*  0x{selection:08X}    PLL1DIVR   0x{divr:08X}\n'
                           + '    '.join(f'D{i}CFGR*  0x{value:08X}'
                                        for i, value in enumerate(dividers, 1))
                           + '\n* Configured fields')
        self.apply_button.configure(state='normal')

    def default(self):
        self.normalized, _, _ = mini_h743.clock_plan()
        for key, variable in self.fields.items():
            variable.set('HSE crystal' if key == 'source' else self.normalized[key])

    def apply(self):
        self.parent.config['miniH743']['clock'], _, _ = self.values()
        self.parent.refresh_clock_summary()
        self.close()

    def close(self):
        self.destroy()
        self.parent.grab_set()


class ProjectDialog(tk.Toplevel):
    def __init__(self, app, create):
        super().__init__(app.root)
        self.app, self.create = app, create
        self.config = {} if create else load(app.project)
        self.mini = 'miniH743' in self.config
        self.core = 'weactCore' in self.config
        self.title('New ArmPascal project' if create else 'ArmPascal project settings')
        self.transient(app.root)
        self.columnconfigure(1, weight=1)
        self.fields = {}
        self.row = 0
        if create:
            parent = ROOT/'examples'
            if app.project and app.project.parent != ROOT:
                parent = app.project.parent.parent
            self.field('Parent folder', 'parent', str(parent if parent.is_dir() else ROOT))
            ttk.Button(self, text='Browse…', command=self.browse).grid(row=0, column=2, padx=8)
            self.field('Project name', 'name', '')
        elif not self.mini and not self.core:
            self.field('Main source', 'source', self.config['source'])
        if self.core:
            target = self.config['target']
            self.field('STM32', 'target', target, (target,))
        elif not self.mini:
            self.field('STM32', 'target', self.config.get('target', 'STM32H743VI'), tuple(TARGETS))
        if not create:
            available = mini_h743.variants(app.project, self.config) if self.mini else ()
            self.field('Configuration', 'profile', self.config.get('profile', 'debug'), ('debug', 'release'))
            if self.mini:
                options = self.config['miniH743']
                variant = options.get('variant', app.project.parent.name)
                self.field('Pascal variant', 'variant', variant, available or (variant,))
                self.clock_summary = tk.StringVar()
                self.refresh_clock_summary()
                ttk.Label(self, textvariable=self.clock_summary).grid(
                    row=self.row, column=0, columnspan=2, sticky='w', padx=8, pady=4)
                if mini_h743.has_clock_tree(app.project):
                    ttk.Button(self, text='Clock Configuration', command=self.clock_settings).grid(
                        row=self.row, column=2, padx=8)
                self.row += 1
                self.flash_summary = tk.StringVar()
                self.fields['variant'].trace_add('write', self.refresh_flash_summary)
                self.refresh_flash_summary()
                ttk.Label(self, textvariable=self.flash_summary).grid(
                    row=self.row, column=0, columnspan=3, sticky='w', padx=8, pady=4)
                self.row += 1
            elif self.core:
                self.field('RTC clock', 'rtcClock', self.config.get('rtcClock', 'LSE'), tuple(weact_core.RTC_CLOCKS))
                source = 'HSI 48 MHz' if self.config['target'] == 'STM32C011F6' else 'HSI 16 MHz · PLL 64 MHz'
                ttk.Label(self, text=f'{source} · LSE crystal 32.768 kHz / LSI 32 kHz nominal').grid(
                    row=self.row, column=0, columnspan=3, sticky='w', padx=8, pady=4)
                self.row += 1
            else:
                for label, key, values in [('FPU', 'fpu', ('auto', 'soft', 'hardware')),
                                           ('RTL', 'rtlProfile', ('compact', 'full'))]:
                    self.field(label, key, self.config.get(key, values[0]), values)
                for label, key in [('Units', 'units'), ('Include directories', 'includeDirs'),
                                   ('Defines', 'defines'), ('Define files', 'definesFiles'),
                                   ('Libraries', 'libraries'), ('Compatibility fixes', 'fixes')]:
                    self.field(label + ' ( | )', key, ' | '.join(self.config.get(key, [])))
            debug = self.config.get('debug', {})
            if (self.mini and available) or self.core:
                ttk.Label(self, text='ST-Link serial').grid(row=self.row, column=0, sticky='w', padx=8)
                self.fields['serial'] = tk.StringVar(value=debug.get('serial', ''))
                self.probe_list = ttk.Combobox(self, textvariable=self.fields['serial'], width=43)
                self.probe_list.grid(row=self.row, column=1, sticky='ew', padx=8)
                ttk.Button(self, text='Find ST-Link', command=self.detect_probes).grid(
                    row=self.row, column=2, padx=8)
                self.row += 1
            else:
                self.field('ST-Link serial', 'serial', debug.get('serial', ''))
            self.field('SWD (kHz)', 'speedKHz', swd_speed(self.config))
            self.under_reset = tk.BooleanVar(value=debug.get('connectUnderReset', False))
            ttk.Checkbutton(self, text='Connect under hardware reset (NRST)',
                            variable=self.under_reset).grid(row=self.row, column=1, sticky='w', padx=8, pady=4)
            self.row += 1
        ttk.Button(self, text='Create' if create else 'Save', command=self.apply).grid(
            row=self.row, column=1, sticky='e', padx=8, pady=10)
        self.bind('<Escape>', lambda _: self.destroy())
        self.grab_set()

    def field(self, label, key, value, options=()):
        ttk.Label(self, text=label).grid(row=self.row, column=0, sticky='w', padx=8, pady=4)
        var = tk.StringVar(value=value)
        self.fields[key] = var
        if options:
            widget = ttk.Combobox(self, textvariable=var, values=options, state='readonly', width=42)
        else:
            widget = ttk.Entry(self, textvariable=var, width=48)
        widget.grid(row=self.row, column=1, sticky='ew', padx=8, pady=4)
        self.row += 1

    def browse(self):
        folder = filedialog.askdirectory(parent=self)
        if folder:
            self.fields['parent'].set(folder)

    def refresh_clock_summary(self):
        self.clock_summary.set(mini_h743.clock_summary(self.app.project, self.config))

    def refresh_flash_summary(self, *_):
        variant = self.fields['variant'].get()
        if variant not in mini_h743.variants(self.app.project, self.config):
            self.flash_summary.set('Build and flash available after the Pascal port is complete')
        elif variant.endswith('W25Qxx'):
            self.flash_summary.set('External QSPI · 0x90000000 · board-specific loader required')
        else:
            self.flash_summary.set('Internal Flash · 0x08000000 · STM32CubeProgrammer')

    def clock_settings(self):
        ClockTreeDialog(self, self.config['miniH743'].get('clock'))

    def detect_probes(self):
        project = self.app.project

        def find():
            with probe_lock(mini=self.mini):
                return cube_probes(cube_programmer(project, self.config), project.parent, self.app.log)

        def display(serials):
            if not self.winfo_exists():
                return
            self.probe_list.configure(values=serials)
            if len(serials) == 1:
                self.fields['serial'].set(serials[0])
            elif serials:
                self.probe_list.focus_set()
            else:
                messagebox.showinfo('ArmPascal', 'No ST-Link found.', parent=self)

        if not self.app.busy:
            self.app.run(find, display)

    def apply(self):
        values = {key: value.get().strip() for key, value in self.fields.items()}
        try:
            if self.create:
                path = scaffold(values['parent'], values['name'], values['target'])
            else:
                path = self.app.project
                debug = self.config.setdefault('debug', {})
                debug.update(serial=values.pop('serial'), speedKHz=int(values.pop('speedKHz')),
                             connectUnderReset=self.under_reset.get())
                if self.mini:
                    self.config['miniH743']['variant'] = values.pop('variant')
                elif not self.core:
                    for key in ('units', 'includeDirs', 'defines', 'definesFiles', 'libraries', 'fixes'):
                        values[key] = [item.strip() for item in values[key].split('|') if item.strip()]
                if native_project(self.config):
                    if values['target'] != self.config['target'] or any(values[key] for key in
                            ('units', 'includeDirs', 'defines', 'definesFiles', 'libraries', 'fixes')):
                        raise ValueError('This native VS Code project uses its original target and unitPaths. '
                                         'Create a compatibility project for these settings.')
                    if values['fpu'] != 'auto' or values['rtlProfile'] != 'compact':
                        raise ValueError('The native project uses its existing FPU and RTL settings.')
                self.config.update(values)
                save(path, self.config)
        except (ValueError, OSError) as exc:
            messagebox.showerror('ArmPascal', str(exc), parent=self)
            return
        self.destroy()
        self.app.set_project(path, open_source=self.create)


class Workspace:
    def __init__(self, root, editor):
        self.root, self.editor = root, editor
        self.inbox = queue.Queue()
        self.project = None
        self.navigation_project = None
        self.active_file = None
        self.active_line = 1
        self.locations = {}
        self.session = None
        self.session_number = 0
        self.deferred_mi = []
        self.busy = False
        self.running = False
        self.stopped = None
        self.scratch = None
        self.profile = tk.StringVar(value='debug')
        self.title = tk.StringVar(value='Open or create an ArmPascal project')
        self.watch = tk.StringVar()
        self.info = tk.StringVar(value='Ready')
        root.title('ArmPascal · Notepad++')
        root.geometry('1000x640')
        root.minsize(760, 440)
        root.protocol('WM_DELETE_WINDOW', self.hide)
        top = ttk.Frame(root, padding=8)
        top.pack(fill='x')
        for label, action in [('New project', self.new), ('Open project', self.open_project),
                              ('WeAct examples', self.open_mini),
                              ('Settings', self.settings), ('Build', lambda: self.start('build')),
                              ('Build & Flash', lambda: self.start('flash')), ('Debug', lambda: self.start('debug')),
                              ('Attach', lambda: self.start('attach')), ('Report', self.report),
                              ('Tools', self.doctor)]:
            ttk.Button(top, text=label, command=lambda callback=action: self.invoke(callback)).pack(
                side='left', padx=2)
        ttk.Combobox(top, state='readonly', textvariable=self.profile, values=('debug', 'release'),
                     width=9).pack(side='right', padx=2)
        ttk.Label(root, textvariable=self.title, padding=(9, 0, 9, 7)).pack(fill='x')
        panes = ttk.Panedwindow(root, orient='vertical')
        panes.pack(fill='both', expand=True, padx=8, pady=(0, 7))
        output_frame = ttk.Frame(panes)
        self.output = tk.Text(output_frame, wrap='none', height=15, state='disabled')
        scrollbar = ttk.Scrollbar(output_frame, command=self.output.yview)
        self.output.configure(yscrollcommand=scrollbar.set)
        self.output.pack(side='left', fill='both', expand=True)
        scrollbar.pack(side='right', fill='y')
        self.output.bind('<Double-Button-1>', self.jump)
        self.output.tag_configure('location', foreground='#16568b', underline=True)
        panes.add(output_frame, weight=3)
        debug_frame = ttk.Frame(panes)
        controls = ttk.Frame(debug_frame, padding=(0, 4))
        controls.pack(fill='x')
        for label, command in [('Continue', '-exec-continue'), ('Pause', '-exec-interrupt'),
                               ('Over', '-exec-next'), ('Into', '-exec-step'), ('Out', '-exec-finish'),
                               ('Stack / locals', 'inspect'), ('Registers', 'registers'),
                               ('Breakpoint', 'breakpoint'), ('Stop', 'stop')]:
            ttk.Button(controls, text=label, command=lambda cmd=command: self.debug_command(cmd)).pack(
                side='left', padx=2)
        notebook = ttk.Notebook(debug_frame)
        notebook.pack(fill='both', expand=True)
        variables = ttk.Frame(notebook)
        watch_bar = ttk.Frame(variables)
        watch_bar.pack(fill='x', pady=4)
        ttk.Entry(watch_bar, textvariable=self.watch).pack(side='left', fill='x', expand=True, padx=4)
        ttk.Button(watch_bar, text='Evaluate', command=lambda: self.debug_command('watch')).pack(
            side='left', padx=4)
        self.details = tk.Text(variables, height=8, wrap='none', state='disabled')
        self.details.pack(fill='both', expand=True)
        notebook.add(variables, text='Debugger')
        panes.add(debug_frame, weight=2)
        ttk.Label(root, textvariable=self.info, padding=(9, 0, 9, 6)).pack(fill='x')
        root.bind('<F5>', lambda _: self.invoke(lambda: self.start('debug')))
        root.bind('<Alt-F9>', lambda _: self.invoke(lambda: self.start('build')))
        root.bind('<F10>', lambda _: self.debug_command('-exec-next'))
        root.bind('<F11>', lambda _: self.debug_command('-exec-step'))
        root.after(30, self.poll)

    def invoke(self, callback):
        try:
            callback()
        except (RuntimeError, ValueError, OSError, KeyError) as exc:
            self.info.set(str(exc))

    def read_editor(self):
        stream = sys.stdin.buffer
        for line in stream:
            try:
                action, row, file = line.decode('utf-8').rstrip('\r\n').split('\t', 2)
                if action == 'definition':
                    file, column, size = file.rsplit('\t', 2)
                    size = int(size)
                    snapshot = stream.read(size).decode('utf-8', errors='replace') if size >= 0 else None
                    self.inbox.put(('definition', (file, int(row), int(column), snapshot)))
                else:
                    self.inbox.put(('editor', (action, int(row), file)))
            except ValueError:
                continue
        self.inbox.put(('editor_closed', ()))

    def go_to_definition(self, file, line, column, snapshot):
        path = Path(file).resolve()
        project = self.project_for_source(path)
        if project:
            self.navigation_project = project
        try:
            name, locations = Navigator(project or self.navigation_project or self.project).find(
                path, line, column, snapshot)
            if len(locations) == 1:
                self.editor.open(*locations[0])
            elif locations:
                self.editor.output(f'Multiple declarations for {name}. Double-click a location.', None)
                for source, row, col in locations:
                    self.editor.output(f'{source}:{row}:{col}', (source, row, col))
            elif name:
                self.editor.output(f'Definition not found: {name}', None)
        except (OSError, ValueError, RuntimeError) as exc:
            self.editor.output(str(exc), None)

    def on_editor(self, action, line, file):
        self.active_file = Path(file).resolve() if file else None
        self.active_line = line
        if action == 'breakpoint':
            self.debug_command(action)
            return
        self.root.deiconify()
        self.root.lift()
        project = self.project_for_source(self.active_file)
        if project and project != self.project and not self.session and not self.busy:
            self.set_project(project)
        if action == 'new':
            self.new()
        elif action in ('build', 'debug', 'flash'):
            if self.active_file and not project and self.active_file.is_relative_to(weact_core.CORE_BOARD/'01-RTC'):
                self.info.set('Select the CoreBoard target before starting the operation.')
                self.open_mini()
            elif self.active_file and not project and self.project:
                self.info.set('The current file is outside the open project. Use the workspace buttons.')
            else:
                self.start(action)

    def project_for_source(self, file):
        if self.project and file:
            config = load(self.project)
            if ('miniH743' in config or 'weactCore' in config) and file.is_relative_to(
                    (self.project.parent/config['source']).resolve().parent):
                return self.project
        return find_project(file)

    def set_project(self, path, open_source=False):
        config = load(path)
        self.project = Path(path).resolve()
        self.navigation_project = self.project
        self.profile.set(config.get('profile', 'debug'))
        variant = config.get('miniH743', {}).get('variant')
        title = f"{config['name']}  ·  {config['target']}"
        if variant:
            title += f'  ·  {variant}'
        self.title.set(f'{title}  ·  {self.project.parent}')
        if open_source:
            self.editor.open(path.parent/config['source'])

    def new(self):
        if not self.busy and not self.session:
            ProjectDialog(self, True)

    def settings(self):
        if self.project and not self.busy and not self.session:
            ProjectDialog(self, False)

    def open_project(self):
        if self.busy or self.session:
            return
        file = filedialog.askopenfilename(parent=self.root, title='Open arm-pascal.json',
                                          filetypes=[('ArmPascal project', 'arm-pascal.json'), ('JSON', '*.json')])
        if file:
            try:
                self.set_project(Path(file), True)
            except (ValueError, OSError, RuntimeError) as exc:
                self.info.set(str(exc))

    def open_mini(self):
        if self.busy or self.session:
            return
        examples = [*mini_h743.register_examples(), *mini_h743.register_examples('STM32H750VB'),
                    *weact_core.register_examples()]
        if not examples:
            self.info.set('No WeAct example sources found.')
            return
        picker = tk.Toplevel(self.root)
        picker.title('WeAct ArmPascal examples')
        picker.transient(self.root)
        listing = tk.Listbox(picker, height=len(examples), width=45, exportselection=False)
        listing.pack(padx=10, pady=(10, 4))
        for path in examples:
            config = load(path)
            listing.insert('end', f"{config['target']} / {config.get('weactCore', path.parent.name)}")
        listing.selection_set(0)
        listing.focus_set()
        def open_selected(_=None):
            selection = listing.curselection()
            if selection:
                self.invoke(lambda: self.set_project(examples[selection[0]], True))
                picker.destroy()
        ttk.Button(picker, text='Open', command=open_selected).pack(pady=(0, 10))
        listing.bind('<Double-Button-1>', open_selected)
        listing.bind('<Return>', open_selected)
        picker.bind('<Escape>', lambda _: picker.destroy())
        picker.grab_set()

    def doctor(self):
        if self.project and not self.busy:
            for tool in tools(self.project, load(self.project)):
                self.log(str(tool))

    def report(self):
        if self.project and not self.busy:
            config = load(self.project)
            path = output_dir(self.project, config, self.profile.get())/'build-statistics.md'
            if path.is_file():
                self.editor.open(path)
            else:
                self.info.set('Build the selected profile to generate its report.')

    def log(self, text):
        self.inbox.put(('log', (text,)))

    def append(self, text):
        if not text:
            return
        self.output.configure(state='normal')
        index = self.output.index('end-1c')
        folder = self.project.parent if self.project else ROOT
        location = diagnostic(text, folder)
        self.output.insert('end', text + '\n', ('location',) if location else ())
        if location:
            self.locations[index.split('.')[0]] = location
        self.output.see('end')
        self.output.configure(state='disabled')
        self.editor.output(text, location)

    def jump(self, event):
        index = self.output.index(f'@{event.x},{event.y}').split('.')[0]
        if index in self.locations:
            self.editor.open(*self.locations[index])
        return 'break'

    def run(self, action, done=None):
        self.busy = True
        def worker():
            try:
                result, error = action(), None
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                result, error = None, str(exc)
            except Exception:
                import traceback
                self.log(traceback.format_exc())
                result, error = None, 'Operation failed. See the output.'
            self.inbox.put(('done', (done, result, error)))
        threading.Thread(target=worker, daemon=True).start()

    def start(self, action):
        if self.busy or self.session:
            self.info.set('Finish the active operation or debug session first.')
            return
        if not self.project:
            self.info.set('Open or create an ArmPascal project first.')
            return
        path, config = self.project, load(self.project)
        if 'miniH743' in config:
            variant = config['miniH743'].get('variant', path.parent.name)
            if variant not in mini_h743.variants(path, config):
                self.info.set(f'{variant}: native ArmPascal port is pending.')
                return
            if action != 'build' and variant.endswith('W25Qxx'):
                self.info.set('This external QSPI image needs the board-specific QSPI loader.')
                return
        if action in ('flash', 'debug'):
            prompt = 'Build and write firmware to the selected STM32?'
            if 'miniH743' in config and path.parent.name == '10-FLASH_EraseProgram':
                prompt += '\n\nRunning this example erases internal Flash 0x08040000–0x080DFFFF.'
            if not messagebox.askyesno('ArmPascal', prompt, parent=self.root):
                return
        self.editor.save(path.parent)
        source = (path.parent/config['source']).resolve()
        if not source.is_relative_to(path.parent):
            self.editor.save(source.parent)
        profile = 'debug' if action in ('debug', 'attach') else self.profile.get()
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.configure(state='disabled')
        self.locations.clear()
        self.editor.clear_output()
        self.session_number += 1
        generation = self.session_number
        self.info.set(f'{action.capitalize()} · {config["target"]} · {profile}')
        self.append(f'{action.capitalize()} {config["name"]} [{config["target"]}, {profile}]')
        def work():
            output = output_dir(path, config, profile)
            if action == 'build':
                return build(path, config, profile, output, self.log)
            output.parent.mkdir(parents=True, exist_ok=True)
            scratch = tempfile.TemporaryDirectory(prefix=action+'-', dir=output.parent)
            try:
                image = build(path, config, profile, Path(scratch.name), self.log)
                if action == 'flash':
                    flash(path, config, image, self.log)
                    scratch.cleanup()
                    return 'Flash verified'
                session = DebugSession(path, config, image, self.log,
                                       lambda name, data: self.inbox.put(('mi', (generation, name, data))),
                                       program=action == 'debug')
                return session, scratch
            except BaseException:
                scratch.cleanup()
                raise
        def finished(result):
            if isinstance(result, tuple):
                self.session, self.scratch = result
                self.info.set('Debugger connected')
            else:
                self.info.set(str(result))
                self.append(str(result))
        self.run(work, finished)

    def debug_command(self, command):
        if self.busy or not self.session:
            return
        session = self.session
        if command == 'stop':
            self.stop()
            return
        if self.running and command != '-exec-interrupt':
            self.info.set('Pause the target first.')
            return
        file, line = self.active_file, self.active_line
        if command == 'breakpoint' and file is None and self.stopped:
            file, line, _ = self.stopped
        watch = self.watch.get().strip()
        if (command == 'breakpoint' and file is None) or (command == 'watch' and not watch):
            return
        def execute():
            gdb = session.gdb
            if command == 'breakpoint':
                return session.toggle_breakpoint(file, line)
            if command == 'watch':
                value = gdb.command('-data-evaluate-expression ' + mi_arg(watch))['value']
                return f'{watch} = {value}'
            if command == 'inspect':
                stack = gdb.command('-stack-list-frames').get('stack', [])
                variables = gdb.command('-stack-list-variables --all-values').get('variables', [])
                return '\n'.join([*(f'#{frame.get("level")} {frame.get("func")}  {frame.get("file", "")}'
                                    f':{frame.get("line", "")}' for item in stack for frame in [item['frame']]),
                                  *(f'{var["name"]} = {var.get("value", "")}' for var in variables)])
            if command == 'registers':
                names = gdb.command('-data-list-register-names')['register-names']
                indices = [str(index) for index, name in enumerate(names)
                           if name in ('sp', 'lr', 'pc', 'xPSR', 'xpsr') or name in {f'r{i}' for i in range(13)}]
                values = gdb.command('-data-list-register-values x ' + ' '.join(indices))['register-values']
                return '\n'.join(f'{names[int(item["number"])]}  {item["value"]}' for item in values)
            gdb.command(command)
            return ''
        self.run(execute, self.show_details)

    def show_details(self, text):
        if text:
            self.details.configure(state='normal')
            self.details.delete('1.0', 'end')
            self.details.insert('end', text)
            self.details.configure(state='disabled')

    def on_mi(self, generation, state, data):
        if generation != self.session_number or not self.session:
            return
        if state == 'running':
            self.running = True
            self.info.set('Target running')
        elif state == 'stopped':
            self.running = False
            frame = data.get('frame', {})
            self.info.set(f'Stopped · {frame.get("func", data.get("reason", ""))}')
            file, line = frame.get('fullname') or frame.get('file'), frame.get('line')
            if file and line:
                self.stopped = self.session.source.location(file, int(line))
                if self.stopped[0].is_file():
                    self.editor.open(*self.stopped)
        elif state == 'closed' and not self.busy:
            self.stop()

    def stop(self):
        session, scratch = self.session, self.scratch
        self.session = self.scratch = self.stopped = None
        self.running = False
        self.session_number += 1
        def close():
            try:
                session.close()
            finally:
                scratch.cleanup()
        self.run(close, lambda _: self.info.set('Debugger closed'))

    def hide(self):
        if self.busy:
            self.info.set('Wait for the current operation to finish.')
        elif self.session:
            self.stop()
        elif self.editor.window:
            self.root.withdraw()
        else:
            self.root.destroy()

    def poll(self):
        handlers = {'log': self.append, 'editor': self.on_editor, 'mi': self.on_mi,
                    'definition': self.go_to_definition}
        pending = []
        for _ in range(200):
            try:
                kind, args = self.inbox.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == 'done':
                    callback, result, error = args
                    self.busy = False
                    if error:
                        self.append(error)
                        self.info.set(error)
                    elif callback:
                        callback(result)
                    deferred, self.deferred_mi = self.deferred_mi, []
                    for item in deferred:
                        self.on_mi(*item)
                elif kind == 'editor_closed':
                    if self.busy:
                        pending.append((kind, args))
                    elif self.session:
                        self.stop()
                        pending.append((kind, args))
                    else:
                        self.root.destroy()
                        return
                elif kind == 'mi' and self.busy and (not self.session or args[1] == 'closed'):
                    self.deferred_mi.append(args)
                else:
                    handlers[kind](*args)
            except (RuntimeError, ValueError, OSError, KeyError) as exc:
                self.info.set(str(exc))
        for item in pending:
            self.inbox.put(item)
        self.root.after(30, self.poll)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--window', type=int, default=0)
    parser.add_argument('--project', type=Path)
    opts = parser.parse_args()
    local = ROOT/'build'/'notepadpp-plugin'/'tcl'
    if local.is_dir():
        os.environ.setdefault('TCL_LIBRARY', str(local/'tcl8.6'))
        os.environ.setdefault('TK_LIBRARY', str(local/'tk8.6'))
    root = tk.Tk()
    view = Workspace(root, Editor(opts.window))
    if opts.window:
        root.withdraw()
        threading.Thread(target=view.read_editor, daemon=True).start()
    if opts.project:
        view.set_project(opts.project)
    root.mainloop()


if __name__ == '__main__':
    main()
