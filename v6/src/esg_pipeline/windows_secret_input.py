"""No-echo Windows console input; no subprocess, arguments, files or getpass fallback.

Uses CONIN$/CONOUT$ directly so Python stream encoding/redirection cannot corrupt
secret entry. Native line editing handles paste/backspace; restore mode on exit.
"""
import ctypes
from ctypes import wintypes

ECHO=0x0004
LINE=0x0002
PROCESSED=0x0001
VT_INPUT=0x0200

class WindowsConsole:
    def __init__(self):
        self.handles=[]
        self.api=ctypes.WinDLL('kernel32',use_last_error=True)
        signatures={
            'CreateFileW':([wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE],wintypes.HANDLE),
            'GetConsoleMode':([wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)],wintypes.BOOL),
            'SetConsoleMode':([wintypes.HANDLE,wintypes.DWORD],wintypes.BOOL),
            'ReadConsoleW':([wintypes.HANDLE,wintypes.LPVOID,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPVOID],wintypes.BOOL),
            'WriteConsoleW':([wintypes.HANDLE,wintypes.LPCWSTR,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPVOID],wintypes.BOOL),
            'CloseHandle':([wintypes.HANDLE],wintypes.BOOL),
        }
        for name,(args,result) in signatures.items():
            fn=getattr(self.api,name);fn.argtypes=args;fn.restype=result
        try:
            self.input=self._open('CONIN$');self.output=self._open('CONOUT$')
        except BaseException:self.close();raise
    def _open(self,name):
        handle=self.api.CreateFileW(name,0xC0000000,3,None,3,0,None)
        if handle==ctypes.c_void_p(-1).value:raise OSError('WINDOWS_CONSOLE_UNAVAILABLE')
        self.handles.append(handle);return handle
    def get_mode(self):
        mode=wintypes.DWORD()
        if not self.api.GetConsoleMode(self.input,ctypes.byref(mode)):raise OSError('WINDOWS_CONSOLE_MODE_UNAVAILABLE')
        return mode.value
    def set_mode(self,mode):
        if not self.api.SetConsoleMode(self.input,mode):raise OSError('WINDOWS_CONSOLE_MODE_FAILED')
    def write(self,text):
        count=wintypes.DWORD()
        if not self.api.WriteConsoleW(self.output,text,len(text),ctypes.byref(count),None):raise OSError('WINDOWS_CONSOLE_PROMPT_FAILED')
    def read_line(self):
        buf=ctypes.create_unicode_buffer(8192);count=wintypes.DWORD()
        try:
            ok=self.api.ReadConsoleW(self.input,buf,len(buf)-1,ctypes.byref(count),None)
            if not ok:
                if ctypes.get_last_error()==995:raise KeyboardInterrupt()
                raise OSError('WINDOWS_CONSOLE_READ_FAILED')
            if count.value==0:raise EOFError('WINDOWS_CONSOLE_INPUT_CANCELLED')
            value=buf[:count.value]
            if not value.endswith(('\r','\n')):raise OSError('WINDOWS_SECRET_INPUT_TOO_LONG')
            return value.rstrip('\r\n')
        finally:ctypes.memset(ctypes.addressof(buf),0,ctypes.sizeof(buf))
    def close(self):
        for handle in reversed(self.handles):self.api.CloseHandle(handle)
        self.handles=[]

def read_secret(prompt,*,console=None):
    console=console if console is not None else WindowsConsole()
    original=None
    try:
        original=console.get_mode()
        console.set_mode((original|LINE|PROCESSED)&~(ECHO|VT_INPUT))
        console.write(prompt)
        return console.read_line()
    finally:
        try:
            if original is not None:console.set_mode(original)
        finally:
            try:console.write('\r\n')
            finally:console.close()
