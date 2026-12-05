"""A dialog whose OK button closes it: the click a test recording must survive.

Run as a child process by tests/test_element_capture.py. Clicking OK destroys
the window at once, so anything that reads the clicked element's ancestors
after the click has reached the application finds nothing: a walk from an
element whose window is gone returns an empty chain, without an error
(measured on the VM).

    python _closing_dialog.py X Y W H

stdout, one line each: ``ready <button hwnd> <cx> <cy>`` once the dialog is up
(button centre in screen pixels), ``closed`` when OK has closed it.
"""

import ctypes
import sys
from ctypes import wintypes

TITLE = "MultyCapture closing dialog"
WM_COMMAND = 0x0111
WM_DESTROY = 0x0002
BN_CLICKED = 0
IDOK = 1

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

    def wndproc(hwnd, msg, wparam, lparam):
        if msg == WM_COMMAND and wparam == (BN_CLICKED << 16 | IDOK):
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            print("closed", flush=True)
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc = WNDPROC(wndproc)                             # kept alive for the window's life
    hinstance = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW(lpfnWndProc=proc, hInstance=hinstance,
                   hbrBackground=6, lpszClassName="MultyCaptureClosingDialog")  # COLOR_WINDOW + 1
    if not user32.RegisterClassW(ctypes.byref(wc)):
        sys.exit("RegisterClassW failed")

    WS_EX_TOPMOST = 0x00000008
    WS_POPUP, WS_CAPTION, WS_VISIBLE, WS_CHILD = 0x80000000, 0x00C00000, 0x10000000, 0x40000000
    dialog = user32.CreateWindowExW(WS_EX_TOPMOST, wc.lpszClassName, TITLE,
                                    WS_POPUP | WS_CAPTION | WS_VISIBLE, x, y, w, h,
                                    None, None, hinstance, None)
    if not dialog:
        sys.exit("CreateWindowExW failed (dialog)")
    button = user32.CreateWindowExW(0, "BUTTON", "OK", WS_CHILD | WS_VISIBLE,
                                    w // 4, h // 4, w // 2, h // 3,
                                    dialog, IDOK, hinstance, None)
    if not button:
        sys.exit("CreateWindowExW failed (button)")
    user32.SetForegroundWindow(dialog)

    r = wintypes.RECT()
    user32.GetWindowRect(button, ctypes.byref(r))
    print(f"ready {button} {(r.left + r.right) // 2} {(r.top + r.bottom) // 2}", flush=True)

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    main()
