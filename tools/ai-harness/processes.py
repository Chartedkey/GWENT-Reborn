"""Own subprocess trees for headless runs."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import time


class Process:
    def __init__(self, command, *, directory, env, stdout, stderr):
        self.job = None
        if os.name == "nt":
            # The gate cannot spawn until it belongs to our job.
            command = [sys.executable, "-B", str(Path(__file__).resolve()), *map(str, command)]
            self.job = WindowsJob()
        try:
            with stdout.open("wb") as out, stderr.open("wb") as err:
                self.child = subprocess.Popen(
                    command, cwd=directory, env=env, stdout=out, stderr=err,
                    stdin=subprocess.PIPE if self.job else subprocess.DEVNULL,
                    start_new_session=self.job is None,
                )
            if self.job:
                self.job.assign(self.child.pid)
                self.child.stdin.write(b"1")
                self.child.stdin.close()
        except BaseException:
            if self.job:
                self.job.close()
                if hasattr(self, "child"):
                    self.child.kill()
                    self.child.wait(timeout=5)
            raise

    @property
    def pid(self):
        return self.child.pid

    def poll(self):
        return self.child.poll()

    def wait(self, timeout):
        return self.child.wait(timeout=timeout)

    def close(self):
        if self.job:
            try:
                self.job.stop()
            finally:
                self.job.close()
        else:
            self.signal_group(signal.SIGTERM)
            try:
                self.child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
            # Clean up children even when their group leader has exited.
            self.signal_group(signal.SIGKILL)
        self.child.wait(timeout=5)

    def signal_group(self, sig):
        try:
            os.killpg(self.pid, sig)
        except ProcessLookupError:
            pass


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    def bind(symbol, result_type, *argtypes):
        function = getattr(kernel, symbol)
        function.restype, function.argtypes = result_type, argtypes
        return function

    CreateJobObject = bind("CreateJobObjectW", wintypes.HANDLE, ctypes.c_void_p, wintypes.LPCWSTR)
    OpenProcess = bind("OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    AssignProcess = bind("AssignProcessToJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE)
    TerminateJob = bind("TerminateJobObject", wintypes.BOOL, wintypes.HANDLE, wintypes.UINT)
    JobInformation = bind("SetInformationJobObject", wintypes.BOOL, wintypes.HANDLE, ctypes.c_int,
                          ctypes.c_void_p, wintypes.DWORD)
    QueryJob = bind("QueryInformationJobObject", wintypes.BOOL, wintypes.HANDLE, ctypes.c_int,
                    ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
    CloseHandle = bind("CloseHandle", wintypes.BOOL, wintypes.HANDLE)

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
            ("min_memory", ctypes.c_size_t), ("max_memory", ctypes.c_size_t),
            ("max_processes", wintypes.DWORD), ("affinity", ctypes.c_size_t),
            ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("basic", BasicLimits), ("io", ctypes.c_uint64 * 6),
            ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
            ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
        ]

    class Accounting(ctypes.Structure):
        _fields_ = [
            ("times", ctypes.c_int64 * 4), ("faults", wintypes.DWORD),
            ("total", wintypes.DWORD), ("active", wintypes.DWORD), ("terminated", wintypes.DWORD),
        ]

    def check(result):
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())
        return result

    class WindowsJob:
        def __init__(self):
            self.handle = check(CreateJobObject(None, None))
            limits = ExtendedLimits()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            try:
                check(JobInformation(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
            except BaseException:
                self.close()
                raise

        def assign(self, pid):
            handle = check(OpenProcess(0x0101, False, pid))  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
            try:
                check(AssignProcess(self.handle, handle))
            finally:
                CloseHandle(handle)

        def stop(self):
            check(TerminateJob(self.handle, 1))
            deadline = time.monotonic() + 5
            result = Accounting()
            while time.monotonic() < deadline:
                check(QueryJob(self.handle, 1, ctypes.byref(result), ctypes.sizeof(result), None))
                if result.active == 0:
                    return
                time.sleep(0.025)
            raise TimeoutError("Windows job still has active processes")

        def close(self):
            CloseHandle(self.handle)


if __name__ == "__main__":
    if sys.stdin.buffer.read(1) != b"1":
        sys.exit(1)
    sys.exit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL))
