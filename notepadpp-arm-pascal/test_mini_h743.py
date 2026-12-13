"""Verify that Notepad++ links the native MiniSTM32H743 Pascal project."""
import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from debugger import Gdb, check_flash_address, flash, mi_arg, tools
from bridge import Editor
import mini_h743
import weact_core
from project import MANIFEST, ROOT, build, build_command, load, output_dir
from test_workspace import Win32, wait_for
from workspace import ProjectDialog, Workspace


def build_example(path, config, profile):
    log = []
    directory = output_dir(path, config, profile)
    try:
        image = build(path, config, profile, directory, log.append)
    except Exception:
        print('\n'.join(log))
        raise
    result = json.loads((directory/'build-result.json').read_text(encoding='utf-8'))
    assert result['scope'] == 'MiniSTM32H743 native Pascal'
    assert result['profile'] == profile
    assert result['variant'] == config['miniH743']['variant']
    assert image.with_suffix('.hex').is_file() and image.with_suffix('.bin').is_file()
    print(f'{path.parent.name} / {result["variant"]} / {profile}: {result["flashBase"]}')
    return image, result


def check_dwarf(path, config, image):
    log = []
    client = Gdb(tools(path, config)[2], image, log.append, lambda *_: None)
    try:
        source = (path.parent/config['source']).resolve()
        names = client.command('-file-list-exec-source-files')['files']
        filename = next(item['file'] for item in names if item.get('fullname') and
                        (image.parent/item['fullname']).resolve() == source)
        lines = client.command('-symbol-list-lines ' + mi_arg(filename))['lines']
        assert any(int(row['pc'], 16) >= 0x08000000 and int(row['line']) > 0 for row in lines)
    finally:
        client.close()


def notepad_build(exe, path, config):
    win = Win32()
    source = path.parent/config['source']
    process = subprocess.Popen([str(exe), '-multiInst', '-nosession', str(source)], cwd=exe.parent)
    hwnd = None
    try:
        hwnd = wait_for(lambda: win.find('Notepad++', pid=process.pid), 'isolated Notepad++')
        wait_for(lambda: win.api.GetMenu(hwnd), 'Notepad++ menu')
        win.plugin_command(hwnd, 'Build project')
        listing = wait_for(lambda: win.find('ListBox', parent=hwnd, control=401), 'ArmPascal Output')
        def finished():
            lines = [win.line(listing, index) for index in range(win.api.SendMessageW(listing, 0x18B, 0, 0))]
            for line in lines:
                if 'Build failed' in line:
                    raise AssertionError('\n'.join(lines))
                if line.rstrip().endswith('arm_pascal.elf'):
                    return True
            return False
        wait_for(finished, 'linked MiniSTM32H743 ELF in Notepad++', timeout=60)
    finally:
        if hwnd:
            win.api.PostMessageW(hwnd, 0x10, 0, 0)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)


def check_clock_dialog(path):
    class TestApp:
        project = path

    app = TestApp()
    app.root = tk.Tk()
    try:
        app.root.withdraw()
        settings = ProjectDialog(app, False)
        settings.clock_settings()
        clock = settings.winfo_children()[-1]
        clock.default()
        assert clock.title().startswith(load(path)['target'])
        assert 'CPU 400' in clock.preview.get() and 'AHB 200' in clock.preview.get()
        clock.fields['ahbDivider'].set('1')
        assert 'disabled' in clock.apply_button.state()
        clock.fields['ahbDivider'].set('2')
        clock.fields['hseMHz'].set('8')
        clock.fields['pllM'].set('2')
        clock.fields['pllN'].set('120')
        assert 'CPU 240' in clock.preview.get() and 'APB4 60' in clock.preview.get()
        clock.fields['source'].set('HSI 64 MHz')
        assert 'disabled' in clock.hse_input.state()
        clock.fields['pllM'].set('8')
        clock.fields['pllN'].set('60')
        assert 'CPU 240' in clock.preview.get() and 'APB4 60' in clock.preview.get()
        clock.apply()
        assert settings.config['miniH743']['clock']['source'] == 'hsi'
        assert 'CPU 240 MHz' in settings.clock_summary.get()
        assert mini_h743.clock_plan({'source': 'hse-bypass'})[1]['clockOscillator'] == 'RCC_HSE_BYPASS'
        return settings.config['miniH743']['clock']
    finally:
        app.root.update_idletasks()
        app.root.destroy()


def check_settings(path, config):
    class TestApp:
        project = path

    app = TestApp()
    app.root = tk.Tk()
    try:
        app.root.withdraw()
        settings = ProjectDialog(app, False)
        assert settings.probe_list is not None
        assert settings.fields['profile'].get() == config['profile']
        assert settings.clock_summary.get() == mini_h743.clock_summary(path, config)
        for variant in mini_h743.variants(path, config):
            settings.fields['variant'].set(variant)
            address = '0x90000000' if variant.endswith('W25Qxx') else '0x08000000'
            assert address in settings.flash_summary.get()
    finally:
        app.root.update_idletasks()
        app.root.destroy()


def check_programmer(path, config, image):
    serial, other = 'STLINKTEST1', 'STLINKTEST2'
    setup = dict(config, debug={'serial': serial.lower()})
    calls = []

    def run_cube(exe, args, folder, log, timeout=30):
        calls.append(args)
        if args == ['-l', 'stlink']:
            return f'ST-LINK SN : {other}\nST-LINK SN : {serial}\n'
        if '-r32' in args:
            capacity = '128 KBytes' if config['target'] == 'STM32H750VB' else '2 MBytes'
            return f'Device ID : 0x450\nNVM size : {capacity}\n'
        return 'Download verified successfully'

    with patch('debugger.cube_run', side_effect=run_cube), patch('debugger.probe_lock', return_value=nullcontext()), \
            patch('debugger.cube_programmer', return_value=Path('STM32_Programmer_CLI.exe')):
        flash(path, setup, image, lambda _: None)
        assert len(calls) == 3 and calls[1][1:5] == ['port=SWD', f'sn={serial}', 'freq=240', 'mode=HotPlug']
        assert calls[2][-4:] == [image.with_suffix('.bin'), '0x08000000', '-v', '-rst']
        calls.clear()
        try:
            flash(path, dict(setup, debug={}), image, lambda _: None)
        except RuntimeError as exc:
            assert 'Select' in str(exc) and calls == [['-l', 'stlink']]
        else:
            raise AssertionError('The MiniSTM32H743 uploader selected an ambiguous probe.')


def check_lcd(path):
    config = load(path)
    assert (path.parent/config['source']).resolve() == mini_h743.EXAMPLES/'03-LCD_Test'/'arm-pascal'/'main.pp'
    check_settings(path, config)
    plan = check_clock_dialog(path)
    check_dwarf_image = None
    for variant in mini_h743.variants(path, config):
        xip = variant.endswith('W25Qxx')
        for profile in ('debug', 'release'):
            clock = plan if profile == 'debug' and not xip else None
            options = {'variant': variant}
            if clock:
                options['clock'] = clock
            image, result = build_example(path, dict(config, miniH743=options), profile)
            directory = image.parent
            assert result['flashBase'] == ('0x90000000' if xip else '0x08000000')
            assert result['sha256'] == hashlib.sha256(image.with_suffix('.bin').read_bytes()).hexdigest()
            link_map = image.with_suffix('.map').read_text(encoding='ascii')
            objects = [Path(name).name for name in re.findall(r'^LOAD (.*)$', link_map, re.M)]
            assert {'st7735.o', 'lcd.o', 'lcd_resources.o', 'spi.o', 'tim.o', 'rtc.o',
                    'stm32h7xx_hal_clock_tree.o', 'stm32h7xx_hal_spi.o'} <= set(objects), objects
            assert all(not name.endswith(('.a', '.c.o')) for name in objects), objects
            clock_unit = (directory/'lcd_build_config.pas').read_text(encoding='ascii')
            assert f'clockCpuHz = {240_000_000 if clock else 400_000_000};' in clock_unit
            assert f"LCDPanel = {int('_1_8' in variant)};" in clock_unit
            if variant == path.parent.name and profile == 'debug':
                check_dwarf_image = image
                check_programmer(path, config, image)
            assets = mini_h743.LCD_ASSETS/('tft18' if '1_8' in variant else 'tft96')
            digest = json.loads((assets/'SHA256.json').read_text(encoding='utf-8'))['pascalSha256']
            assert digest == hashlib.sha256((directory/'lcd_resources.pas').read_bytes()).hexdigest()
    check_dwarf(path, config, check_dwarf_image)
    return config


def check_weact_examples():
    root = tk.Tk()
    root.withdraw()
    try:
        app = Workspace(root, Editor(0))
        labels = [*(f'{target} / 01-RTC' for target in weact_core.TARGETS),
                  'STM32H750VB / 01-GPIO', 'STM32H750VB / 07-ADC_Test',
                  'STM32H750VB / 11-ExtMem_Boot_USB']
        for label in labels:
            app.open_mini()
            picker = next(widget for widget in root.winfo_children() if isinstance(widget, tk.Toplevel))
            controls = picker.winfo_children()
            listing = next(widget for widget in controls if isinstance(widget, tk.Listbox))
            selected = listing.get(0, 'end').index(label)
            listing.selection_clear(0, 'end')
            listing.selection_set(selected)
            next(widget for widget in controls if isinstance(widget, ttk.Button)).invoke()
            config = load(app.project)
            source = (app.project.parent/config['source']).resolve()
            assert app.project_for_source(source) == app.project
            settings = ProjectDialog(app, False)
            assert settings.probe_list is not None
            if 'weactCore' in config:
                assert settings.fields['rtcClock'].get() == config.get('rtcClock', 'LSE')
                settings.fields['rtcClock'].set('LSI')
                with patch('workspace.save') as persist:
                    settings.apply()
                saved = persist.call_args.args[1]
                options = build_command(app.project, saved, 'release', output_dir(app.project, saved, 'release'))
                assert options[options.index('--rtc-clock')+1] == 'LSI'
            else:
                assert 'HSE 25 MHz' in settings.clock_summary.get()
                if label.endswith('/ 11-ExtMem_Boot_USB'):
                    assert 'HSI48 + CRS for USB' in settings.clock_summary.get()
                    assert 'AHB 120 MHz · APB 60 MHz' in settings.clock_summary.get()
                assert '0x08000000' in settings.flash_summary.get()
                settings.destroy()
            app.start('build')

            def finished():
                root.update()
                return not app.busy

            wait_for(finished, f'{label} linked from workspace selection', timeout=60)
            output = output_dir(app.project, config, app.profile.get())
            result = json.loads((output/'build-result.json').read_text(encoding='utf-8'))
            assert result['status'] == 'passed' and result['target'] == config['target']
            assert (output/'arm_pascal.elf').name in app.output.get('1.0', 'end')
            print(f'Notepad++ workspace selected and built {label}')
    finally:
        root.update_idletasks()
        root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--notepad', type=Path)
    args = parser.parse_args()
    tcl = ROOT/'build'/'notepadpp-plugin'/'tcl'
    if tcl.is_dir():
        os.environ.setdefault('TCL_LIBRARY', str(tcl/'tcl8.6'))
        os.environ.setdefault('TK_LIBRARY', str(tcl/'tk8.6'))
    manifests = mini_h743.register_examples()
    gpio = mini_h743.EXAMPLES/'01-GPIO'/MANIFEST
    assert gpio in manifests
    config = load(gpio)
    assert config['target'] == 'STM32H743VI'
    assert config['source'] == 'arm-pascal/main.pp'
    check_settings(gpio, config)
    image, result = build_example(gpio, dict(config, miniH743={'variant': '01-GPIO'}), 'debug')
    assert result['flashBase'] == '0x08000000'
    check_flash_address(config, image)
    check_dwarf(gpio, config, image)
    check_programmer(gpio, config, image)
    qspi = dict(config, miniH743={'variant': '01-GPIO-W25Qxx'})
    for profile in ('debug', 'release'):
        image, result = build_example(gpio, qspi, profile)
        assert result['flashBase'] == '0x90000000'
        try:
            check_flash_address(qspi, image)
        except RuntimeError as exc:
            assert 'QSPI' in str(exc)
        else:
            raise AssertionError('The internal Flash action accepted an external QSPI image.')
    for path in manifests:
        if path.parent.name == mini_h743.LCD_PROJECT:
            continue
        config = load(path)
        check_settings(path, config)
        config = dict(config, miniH743={'variant': path.parent.name})
        for profile in ('debug', 'release'):
            if path == gpio and profile == 'debug':
                continue
            image, result = build_example(path, config, profile)
            assert result['flashBase'] == '0x08000000'
            check_programmer(path, config, image)
    lcd = mini_h743.EXAMPLES/'03-LCD_Test'/MANIFEST
    assert lcd in manifests
    check_lcd(lcd)
    lcd_h750 = mini_h743.H750_EXAMPLES/'03-LCD_Test'/MANIFEST
    assert lcd_h750 in mini_h743.register_examples('STM32H750VB')
    check_lcd(lcd_h750)
    check_weact_examples()
    if args.notepad:
        for path in manifests:
            notepad_build(args.notepad.resolve(), path, load(path))
            print(f'Notepad++: Alt+F9 linked {path.parent.name}')


if __name__ == '__main__':
    main()
