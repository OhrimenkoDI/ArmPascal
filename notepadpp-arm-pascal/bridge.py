"""Messages exchanged with the Notepad++ DLL."""
import ctypes
from ctypes import wintypes
from pathlib import Path

WM_COPYDATA = 0x004A
MAGIC = 0x41504331


class CopyData(ctypes.Structure):
    _fields_ = [('tag', wintypes.WPARAM), ('size', wintypes.DWORD), ('data', ctypes.c_void_p)]


class Editor:
    def __init__(self, window):
        self.window = window

    def send(self, message):
        if not self.window:
            return False
        sender = ctypes.windll.user32.SendMessageTimeoutW
        sender.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                           wintypes.UINT, wintypes.UINT, ctypes.POINTER(wintypes.WPARAM))
        sender.restype = wintypes.LPARAM
        text = ctypes.create_unicode_buffer(message)
        packet = CopyData(MAGIC, ctypes.sizeof(text), ctypes.addressof(text))
        result = wintypes.WPARAM()
        return bool(sender(self.window, WM_COPYDATA, 0, ctypes.addressof(packet), 2, 5000,
                           ctypes.byref(result)) and result.value)

    def save(self, folder):
        if self.window and not self.send(f'save\t{folder.resolve()}'):
            raise RuntimeError('Notepad++ could not save the open project files.')

    def open(self, file, line=1, column=1):
        path = Path(file).resolve(strict=True)
        if self.window and not self.send(f'open\t{line}\t{column}\t{path}'):
            raise RuntimeError('Could not open source in Notepad++.')

    def clear_output(self):
        self.send('clear\t')

    def output(self, text, location):
        file, line, column = location or ('', 1, 1)
        self.send(f'output\t{line}\t{column}\t{file}\t{text[:16000]}')
