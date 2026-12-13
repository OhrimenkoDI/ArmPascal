"""Check Pascal name resolution and jumps in a running Notepad++."""
import argparse
import ctypes
from pathlib import Path
import subprocess
import tempfile

from navigation import Navigator
from project import ROOT
from test_workspace import Win32, wait_for


MAIN = """program NavigationTest;
uses TargetUnit in 'UnitSource.pas';
var Counter: LongWord;
procedure Probe(const Step: LongWord);
var Counter: LongWord;
  procedure Inner;
  begin
    Counter := Step;
  end;
begin
  Inner;
end;
begin
  Counter := TargetUnit.PublicValue;
  Execute(Counter);
  { Ignore Execute here. }
end.
"""

UNIT = """unit TargetUnit;
interface
const PublicValue = 3;
procedure Execute(Count: LongWord);
implementation
var PrivateValue: LongWord;
procedure Execute(Count: LongWord);
begin
  PrivateValue := Count;
end;
end.
"""


def at(source, text):
    position = source.index(text)
    return source.count('\n', 0, position)+1, position-source.rfind('\n', 0, position)


def write_source(path, content):
    path.write_bytes(content.replace('\n', '\r\n').encode('ascii'))


def check_resolver(main, unit):
    def locate(needle, source=MAIN):
        return Navigator().find(main, *at(source, needle), source)[1]

    assert locate('TargetUnit in') == [(unit, 1, 6)]
    assert locate("'UnitSource") == [(unit, 1, 6)]
    assert locate('Counter := Step') == [(main, 5, 5)]
    assert locate('Step;') == [(main, 4, 23)]
    assert locate('Counter := Target') == [(main, 3, 5)]
    assert locate('PublicValue;') == [(unit, 3, 7)]
    assert locate('Execute(Counter)') == [(unit, 7, 11)]
    assert not locate('Execute here')
    edited = MAIN.replace('TargetUnit.PublicValue', 'PrivateValue')
    assert not locate('PrivateValue;', edited)
    assert locate('Counter := Step', '\n'+MAIN) == [(main, 6, 5)]
    overloads = ('procedure Choice(A: Byte); overload; begin end;\n'
                 'procedure Choice(A: Word); overload; begin end;\n')
    edited = MAIN.replace('procedure Probe', overloads+'procedure Probe').replace('Execute(Counter)', 'Choice(Counter)')
    assert locate('Choice(Counter)', edited) == [(main, 4, 11), (main, 5, 11)]


def check_mini():
    project = ROOT/'examples/MiniSTM32H743/03-LCD_Test/arm-pascal.json'
    if not project.is_file():
        return
    source = project.parent/'arm-pascal'/'main.pp'
    for text, module in [('board_main,', 'board_main.pas'), ('LCD_ShowString(4, 62', 'lcd.pas'),
                         ('LCDTestFrames);', 'main.pp'), ('WRITE_REG(PtrUInt', 'stm32h743xx.pas')]:
        locations = Navigator(project).find(source, *at(source.read_text(), text))[1]
        assert len(locations) == 1 and locations[0][0].name == module, (text, locations)


def check_editor(exe, main, unit):
    win = Win32()
    send = win.api.SendMessageW
    editor = subprocess.Popen([str(exe), '-multiInst', '-nosession', str(main)], cwd=exe.parent)
    hwnd = None
    try:
        hwnd = wait_for(lambda: win.find('Notepad++', pid=editor.pid), 'Notepad++')
        view = wait_for(lambda: win.find('Scintilla', parent=hwnd), 'Pascal editor')
        wait_for(lambda: send(view, 2006, 0, 0) == len(main.read_bytes()), 'loaded Pascal source')

        def place(source, needle):
            line, column = at(source, needle)
            position = send(view, 2167, line-1, 0) + column-1
            send(view, 2025, position, 0)
            return position

        def on_line(row, column):
            return send(view, 2008, 0, 0) == send(view, 2167, row-1, 0) + column-1

        def active(file):
            title = ctypes.create_unicode_buffer(2048)
            win.api.GetWindowTextW(hwnd, title, len(title))
            return file.name in title.value

        # Insert a newline in the current buffer without saving it.
        send(view, 2025, 0, 0)
        send(view, 2329, 0, 0)  # SCI_NEWLINE
        wait_for(lambda: send(view, 2159, 0, 0), 'modified source buffer')
        place('\n'+MAIN, 'Counter := Step')
        win.plugin_command(hwnd, 'Go to Definition')
        wait_for(lambda: on_line(6, 5), 'declaration in the unsaved buffer')
        assert main.read_bytes().startswith(b'program')
        send(view, 2176, 0, 0)  # SCI_UNDO

        # Use the actual Scintilla click coordinates of a unit in the uses clause.
        position = place(MAIN, 'TargetUnit in')
        x = send(view, 2164, 0, position)+2  # SCI_POINTXFROMPOSITION
        y = send(view, 2165, 0, position)+4  # SCI_POINTYFROMPOSITION
        point = x | y << 16
        send(view, 0x0201, 0x0009, point)  # WM_LBUTTONDOWN, MK_CONTROL | MK_LBUTTON
        send(view, 0x0202, 0x0008, point)  # WM_LBUTTONUP, MK_CONTROL
        wait_for(lambda: active(unit) and on_line(1, 6), 'Ctrl+click to the unit header')

        send(hwnd, 1024+1000+28, 0, 0)  # NPPM_ACTIVATEDOC, first tab in the main view
        assert active(main)
        place(MAIN, 'Execute(Counter)')
        win.plugin_command(hwnd, 'Go to Definition')
        wait_for(lambda: active(unit) and on_line(7, 11), 'jump to a routine implementation')
    finally:
        if hwnd:
            win.api.PostMessageW(hwnd, 0x0010, 0, 0)
        try:
            editor.wait(timeout=10)
        except subprocess.TimeoutExpired:
            editor.terminate()
            editor.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--notepad', type=Path)
    args = parser.parse_args()
    output = ROOT/'build'/'notepadpp-plugin'
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix='navigation-') as name:
        main_path = Path(name)/'NavigationTest.pp'
        unit = Path(name)/'UnitSource.pas'
        write_source(main_path, MAIN)
        write_source(unit, UNIT)
        check_resolver(main_path, unit)
        check_mini()
        print('Pascal scopes, direct imports, source overlays and MiniSTM32H743 passed')
        if args.notepad:
            check_editor(args.notepad.resolve(), main_path, unit)
            print('Notepad++ menu, Ctrl+click and unsaved-buffer jumps passed')


if __name__ == '__main__':
    main()
