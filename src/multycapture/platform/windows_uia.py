"""UI Automation lookups for the Windows backend: which element is under a point.

Used only by test recordings. Three constraints shape it, all measured or
documented rather than assumed:

- **It runs inside the low-level mouse hook.** pynput calls ``on_click`` from
  the hook procedure itself, and Windows silently removes a hook that takes
  longer than ``LowLevelHooksTimeout`` (at most one second). So the lookup is
  a single cross-process call, ``ElementFromPointBuildCache``, that brings back
  every property at once; walking up to the element's ancestors (13-65 ms on
  CAD interfaces) is not done here.
- **Set-up is expensive and per-process.** Importing comtypes and generating
  the UIAutomationClient module took about one second on the test VM; the
  first client created in a process took another ~70 ms before its first
  answer, the next ones ~6 ms. :meth:`UiaLookup.prepare` pays all of that when
  a recording starts, so the first click does not.
- **A hung application must not hang the hook.** UIA waits 2 s to connect and
  20 s for an answer by default; both are lowered to :data:`TIMEOUT_MS`.

COM objects belong to the thread that created them, and the lookup happens on
pynput's hook thread, not the one that called ``prepare``: each thread gets its
own client, created on its first lookup.
"""

from __future__ import annotations

import threading
from typing import Optional

from ..model import ElementInfo, Rect

# Every lookup measured on Inventor and SolidWorks finished within 33 ms. A
# quarter of a second leaves room for a slow provider while staying well inside
# the hook timeout when an application stops answering.
TIMEOUT_MS = 250

# UIA property ids, fetched together in one round trip.
_RUNTIME_ID = 30000
_BOUNDING_RECTANGLE = 30001
_PROCESS_ID = 30002
_CONTROL_TYPE = 30003
_NAME = 30005
_AUTOMATION_ID = 30011
_CLASS_NAME = 30012
_FRAMEWORK_ID = 30024
_PROPERTIES = (
    _RUNTIME_ID, _BOUNDING_RECTANGLE, _PROCESS_ID, _CONTROL_TYPE,
    _NAME, _AUTOMATION_ID, _CLASS_NAME, _FRAMEWORK_ID,
)


class UiaLookup:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._module = None                    # comtypes.gen.UIAutomationClient
        self._control_types: dict[int, str] = {}
        self._local = threading.local()        # per-thread (client, cache request)

    @property
    def ready(self) -> bool:
        return self._module is not None

    def prepare(self) -> None:
        """Load UIA and warm it up, so the first lookup in the hook is cheap.

        Failure leaves the lookup unavailable rather than raising: a test
        recording without element names is still a recording.
        """
        with self._lock:
            if self._module is not None:
                return
            try:
                import comtypes.client
                comtypes.client.GetModule("UIAutomationCore.dll")
                from comtypes.gen import UIAutomationClient as uia_module
            except Exception:
                return
            # Names straight from the type library ("Button", "TreeItem"), so
            # there is no hand-written table to fall out of date.
            self._control_types = {
                getattr(uia_module, n): n[len("UIA_"):-len("ControlTypeId")]
                for n in dir(uia_module)
                if n.startswith("UIA_") and n.endswith("ControlTypeId")
            }
            self._module = uia_module

        # The first client in a process is the slow one; make it here, on a
        # thread of its own, rather than on the hook thread at the first click.
        warm = threading.Thread(target=self.element_at, args=(0, 0), daemon=True)
        warm.start()
        warm.join(timeout=5.0)

    def element_at(self, x: int, y: int) -> Optional[ElementInfo]:
        if self._module is None:
            return None     # never pay the set-up inside the hook
        try:
            uia, request = self._client()
            element = uia.ElementFromPointBuildCache(
                self._module.tagPOINT(int(x), int(y)), request
            )
            return self._describe(element)
        except Exception:
            return None

    # ------------------------------------------------------------------ #
    def _client(self):
        client = getattr(self._local, "client", None)
        if client is not None:
            return client

        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass    # the thread already chose its apartment; UIA works in either

        mod = self._module
        uia = comtypes.client.CreateObject(mod.CUIAutomation8, interface=mod.IUIAutomation2)
        uia.ConnectionTimeout = TIMEOUT_MS
        uia.TransactionTimeout = TIMEOUT_MS
        request = uia.CreateCacheRequest()
        for prop in _PROPERTIES:
            request.AddProperty(prop)
        self._local.client = (uia, request)
        return self._local.client

    def _describe(self, element) -> Optional[ElementInfo]:
        if element is None:
            return None
        r = element.CachedBoundingRectangle
        rect = Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)
        runtime_id = element.GetCachedPropertyValue(_RUNTIME_ID) or ()
        control_type = element.CachedControlType
        return ElementInfo(
            source="uia",
            name=element.CachedName or "",
            automation_id=element.CachedAutomationId or "",
            control_type=self._control_types.get(control_type, str(control_type)),
            class_name=element.CachedClassName or "",
            framework=element.CachedFrameworkId or "",
            pid=int(element.CachedProcessId or 0),
            rect=rect,
            runtime_id=[int(v) for v in runtime_id],
        )
