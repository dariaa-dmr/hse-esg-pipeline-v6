"""Windows-only owned process tree supervisor.

The launcher retains the private kill-on-close Job handle and assigns this
gated supervisor BEFORE releasing START. Standalone compatibility owns its Job
locally. Never enumerate/kill by port or process name.
"""
import ctypes,os,subprocess,sys
from ctypes import wintypes as W

def own_job():
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    class BASIC(ctypes.Structure):
        _fields_=[('PerProcessUserTimeLimit',ctypes.c_longlong),('PerJobUserTimeLimit',ctypes.c_longlong),('LimitFlags',W.DWORD),('MinimumWorkingSetSize',ctypes.c_size_t),('MaximumWorkingSetSize',ctypes.c_size_t),('ActiveProcessLimit',W.DWORD),('Affinity',ctypes.c_size_t),('PriorityClass',W.DWORD),('SchedulingClass',W.DWORD)]
    class IO(ctypes.Structure):
        _fields_=[(n,ctypes.c_ulonglong) for n in ['ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount']]
    class EXTENDED(ctypes.Structure):
        _fields_=[('BasicLimitInformation',BASIC),('IoInfo',IO),('ProcessMemoryLimit',ctypes.c_size_t),('JobMemoryLimit',ctypes.c_size_t),('PeakProcessMemoryUsed',ctypes.c_size_t),('PeakJobMemoryUsed',ctypes.c_size_t)]
    k.CreateJobObjectW.argtypes=[ctypes.c_void_p,W.LPCWSTR];k.CreateJobObjectW.restype=W.HANDLE
    k.SetInformationJobObject.argtypes=[W.HANDLE,ctypes.c_int,ctypes.c_void_p,W.DWORD];k.SetInformationJobObject.restype=W.BOOL
    k.GetCurrentProcess.restype=W.HANDLE
    k.AssignProcessToJobObject.argtypes=[W.HANDLE,W.HANDLE];k.AssignProcessToJobObject.restype=W.BOOL
    k.CloseHandle.argtypes=[W.HANDLE];k.CloseHandle.restype=W.BOOL
    job=k.CreateJobObjectW(None,None)
    if not job:raise ctypes.WinError(ctypes.get_last_error())
    info=EXTENDED();info.BasicLimitInformation.LimitFlags=0x2000 # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job,9,ctypes.byref(info),ctypes.sizeof(info)) or not k.AssignProcessToJobObject(job,k.GetCurrentProcess()):
        err=ctypes.get_last_error();k.CloseHandle(job);raise ctypes.WinError(err)
    return job # deliberately non-inheritable; retained until supervisor exit

def main():
    if os.name!='nt':raise RuntimeError('Windows supervisor only')
    args=sys.argv[1:]
    if args[:1]==['--parent-job']:
        # Parent owns/assigns Job before releasing this gate. EOF means abort.
        if sys.stdin.readline().strip()!='START':return 125
        args=args[1:]
    else:
        job=own_job() # standalone compatibility; launcher uses parent-owned Job
    child=subprocess.Popen(args)
    return child.wait()
if __name__=='__main__':
    try:code=main()
    except (OSError,RuntimeError) as e:print('WINDOWS_CHILD_SETUP_FAILED: '+str(e),file=sys.stderr,flush=True);code=1
    sys.exit(code)
