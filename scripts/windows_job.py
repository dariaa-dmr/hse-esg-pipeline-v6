"""Launcher-owned Windows Job handle; assignment precedes the child's START gate."""
import ctypes
from ctypes import wintypes as W

class WindowsJob:
    def __init__(self):
        self.k=ctypes.WinDLL('kernel32',use_last_error=True);k=self.k
        class Basic(ctypes.Structure):
            _fields_=[('user',ctypes.c_longlong),('job_user',ctypes.c_longlong),('flags',W.DWORD),('min_ws',ctypes.c_size_t),('max_ws',ctypes.c_size_t),('limit',W.DWORD),('affinity',ctypes.c_size_t),('priority',W.DWORD),('scheduling',W.DWORD)]
        class IO(ctypes.Structure):
            _fields_=[(n,ctypes.c_ulonglong) for n in ['read','write','other','read_bytes','write_bytes','other_bytes']]
        class Extended(ctypes.Structure):
            _fields_=[('basic',Basic),('io',IO),('process_mem',ctypes.c_size_t),('job_mem',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
        for name,args,ret in [
            ('CreateJobObjectW',[ctypes.c_void_p,W.LPCWSTR],W.HANDLE),
            ('SetInformationJobObject',[W.HANDLE,ctypes.c_int,ctypes.c_void_p,W.DWORD],W.BOOL),
            ('AssignProcessToJobObject',[W.HANDLE,W.HANDLE],W.BOOL),
            ('QueryInformationJobObject',[W.HANDLE,ctypes.c_int,ctypes.c_void_p,W.DWORD,ctypes.POINTER(W.DWORD)],W.BOOL),
            ('TerminateJobObject',[W.HANDLE,W.UINT],W.BOOL),
            ('CloseHandle',[W.HANDLE],W.BOOL)]:
            f=getattr(k,name);f.argtypes=args;f.restype=ret
        self.handle=k.CreateJobObjectW(None,None)
        if not self.handle:raise ctypes.WinError(ctypes.get_last_error())
        info=Extended();info.basic.flags=0x2000
        if not k.SetInformationJobObject(self.handle,9,ctypes.byref(info),ctypes.sizeof(info)):
            err=ctypes.get_last_error();self.close();raise ctypes.WinError(err)
    def assign(self,child):
        if not self.k.AssignProcessToJobObject(self.handle,int(child._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
    def pids(self):
        slots=16
        while slots<=65536:
            buf=ctypes.create_string_buffer(8+slots*ctypes.sizeof(ctypes.c_size_t));used=W.DWORD()
            if self.k.QueryInformationJobObject(self.handle,3,buf,len(buf),ctypes.byref(used)):
                count=ctypes.c_uint32.from_buffer(buf,4).value
                return [ctypes.c_size_t.from_buffer(buf,8+i*ctypes.sizeof(ctypes.c_size_t)).value for i in range(count)]
            err=ctypes.get_last_error()
            if err!=234:raise ctypes.WinError(err)
            slots*=2
        raise RuntimeError('OWNED_JOB_PID_LIST_TOO_LARGE')
    def kill(self):
        if not self.k.TerminateJobObject(self.handle,1):raise ctypes.WinError(ctypes.get_last_error())
    def close(self):
        if self.handle:
            handle=self.handle;self.handle=None
            if not self.k.CloseHandle(handle):raise ctypes.WinError(ctypes.get_last_error())
