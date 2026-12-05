"""A window that stops answering the moment UI Automation asks it something.

Run as a child process by tests/test_element_capture.py. It has to be a
separate process: a hung application is never MultyCapture itself, and UIA
treats a provider in its own process differently from one in another.

A standard control will not do. Windows reads a Win32 button's text without
asking its thread, so a button whose thread sleeps still answers at once
(measured on the VM: 5 ms, full name). This window has a class of its own and
blocks on WM_GETOBJECT, the message UIA sends to ask a window for its
provider, so the lookup has to wait on it.

    python _hung_window.py X Y W H HANG_S

stdout, one line each: ``ready <hwnd>`` once the window is up, ``asked`` each
time a WM_GETOBJECT arrives (just before blocking on it). It blocks on every
one, so a request from someone else before the test's own cannot leave the
window answering again by the time the test asks.
"""

import ctypes
import sys
import time
from ctypes import wintypes

TITLE = "MultyCapture hung probe"
WM_GETOBJECT = 0x003D
WM_DESTROY = 0x0002

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
    ]


def main() -> None:
    x, y, w, h = (int(v) for v in sys.argv[1:5])
    hang_s = float(sys.argv[5])

    def wndproc(hwnd, msg, wparam, lparam):
        if msg == WM_GETOBJECT:
            print("asked", flush=True)
            time.sleep(hang_s)                          # not answering
        elif msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc = WNDPROC(wndproc)                             # kept alive for the window's life
    hinstance = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW(lpfnWndProc=proc, hInstance=hinstance,
                   hbrBackground=6, lpszClassName="MultyCaptureHungProbe")  # COLOR_WINDOW + 1
    if not user32.RegisterClassW(ctypes.byref(wc)):
        sys.exit("RegisterClassW failed")

    WS_EX_TOPMOST = 0x00000008
    WS_POPUP, WS_VISIBLE = 0x80000000, 0x10000000
    hwnd = user32.CreateWindowExW(WS_EX_TOPMOST, wc.lpszClassName, TITLE,
                                  WS_POPUP | WS_VISIBLE, x, y, w, h,
                                  None, None, hinstance, None)
    if not hwnd:
        sys.exit("CreateWindowExW failed")
    print(f"ready {hwnd}", flush=True)

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    main()
