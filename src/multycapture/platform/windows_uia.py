"""UI Automation lookups for the Windows backend: which element is under a point.

Used only by test recordings. Three constraints shape it, all measured or
documented rather than assumed:

- **It runs inside the low-level mouse hook.** pynput calls ``on_click`` from
  the hook procedure itself, and Windows silently removes a hook that takes
  longer than ``LowLevelHooksTimeout`` (at most one second). So the lookup is
  a single cross-process call, ``ElementFromPointBuildCache``, that brings back
  every property at once.
- **The ancestors are read in two parts.** After the click the application may
  close the very dialog the element sat in, and a walk from it then returns
  nothing, without an error (measured), so the walk starts in the hook. UIA
  cannot cache ancestors with the element (``TreeScope_Ancestors`` is rejected
  with E_INVALIDARG): it is one call per level, ~1.5 ms for a Win32 window but
  30-40 ms for each container of Inventor's ribbon, 150-195 ms for a ribbon
  button. So the hook walks for :data:`HOOK_WALK_BUDGET_S`, enough for a
  dialog, and :attr:`ElementInfo.resume_walk` carries on from there on the
  writer thread, under :data:`RESUME_WALK_BUDGET_S`, before the event is
  written. A window gone by then leaves the chain marked incomplete.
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
import time
from typing import Callable, Optional, TypeVar

from ..model import AncestorInfo, ElementInfo, Rect

# Every lookup measured on Inventor and SolidWorks finished within 33 ms. A
# quarter of a second leaves room for a slow provider while staying well inside
# the hook timeout when an application stops answering.
TIMEOUT_MS = 250

# The walk in the hook stops starting new calls after this long; one already
# running can still take TIMEOUT_MS, so the worst case stays well under the
# hook's second. A Win32 dialog's levels cost ~1.5 ms each.
HOOK_WALK_BUDGET_S = 0.050

# Off the hook, only the writer waits: room for a ribbon's 30-40 ms levels.
RESUME_WALK_BUDGET_S = 1.0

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


T = TypeVar("T")


def walk_ancestors(
    element: T,
    parent_of: Callable[[T], Optional[T]],
    is_root: Callable[[T], bool],
    describe: Callable[[T], AncestorInfo],
    budget_s: float = HOOK_WALK_BUDGET_S,
    clock: Callable[[], float] = time.perf_counter,
) -> tuple[list[AncestorInfo], bool]:
    """The chain of containers above ``element``, and whether it is complete.

    Stops at the root (not included): complete. Stops when the budget runs
    out, a call fails, or there is no parent short of the root, which is what
    UIA answers once the element's window is gone: what was read so far,
    incomplete.
    """
    deadline = clock() + budget_s
    chain: list[AncestorInfo] = []
    while True:
        if clock() > deadline:
            return chain, False
        try:
            element = parent_of(element)
            if not element:
                return chain, False
            if is_root(element):
                return chain, True
            chain.append(describe(element))
        except Exception:
            return chain, False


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

        # The first client in a process is the slow one, and so is the first
        # walk; make both here, on a thread of its own, rather than on the hook
        # thread at the first click.
        warm = threading.Thread(target=self.element_at, args=(0, 0), daemon=True)
        warm.start()
        warm.join(timeout=5.0)

    def element_at(self, x: int, y: int) -> Optional[ElementInfo]:
        if self._module is None:
            return None     # never pay the set-up inside the hook
        try:
            uia, request, walker, root_id = self._client()
            element = uia.ElementFromPointBuildCache(
                self._module.tagPOINT(int(x), int(y)), request
            )
            info = self._describe(element)
        except Exception:
            return None
        if info is None:
            return None
        reached = [element]     # the last element in the chain: a resume starts there

        def describe(e) -> AncestorInfo:
            ancestor = self._describe_ancestor(e)
            reached[0] = e
            return ancestor

        info.ancestors, info.ancestors_complete = walk_ancestors(
            element,
            parent_of=lambda e: walker.GetParentElementBuildCache(e, request),
            is_root=lambda e: _runtime_id(e) == root_id,
            describe=describe,
            budget_s=HOOK_WALK_BUDGET_S,
        )
        if not info.ancestors_complete:
            info.resume_walk = lambda: self._resume_walk(info, reached[0])
        return info

    def _resume_walk(self, info: ElementInfo, start) -> None:
        """Carry on a cut-short walk from ``start``, on the calling thread.

        UIA elements can be used from any thread of the process (measured: a
        walk from another thread answered in 5 ms); this one gets its own
        client, as every thread does.
        """
        info.resume_walk = None
        try:
            uia, request, walker, root_id = self._client()
        except Exception:
            return
        more, complete = walk_ancestors(
            start,
            parent_of=lambda e: walker.GetParentElementBuildCache(e, request),
            is_root=lambda e: _runtime_id(e) == root_id,
            describe=self._describe_ancestor,
            budget_s=RESUME_WALK_BUDGET_S,
        )
        info.ancestors = info.ancestors + more
        info.ancestors_complete = complete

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
        # The control view: what a user sees as controls, without the purely
        # structural elements, and what a replay would search.
        walker = uia.ControlViewWalker
        # The desktop ends every walk; compared by runtime id, which is cached,
        # so recognising it costs no round trip.
        root_id = _runtime_id(uia.GetRootElementBuildCache(request))
        self._local.client = (uia, request, walker, root_id)
        return self._local.client

    def _describe(self, element) -> Optional[ElementInfo]:
        if element is None:
            return None
        r = element.CachedBoundingRectangle
        rect = Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)
        return ElementInfo(
            source="uia",
            name=element.CachedName or "",
            automation_id=element.CachedAutomationId or "",
            control_type=self._control_type(element),
            class_name=element.CachedClassName or "",
            framework=element.CachedFrameworkId or "",
            pid=int(element.CachedProcessId or 0),
            rect=rect,
            runtime_id=_runtime_id(element),
        )

    def _describe_ancestor(self, element) -> AncestorInfo:
        return AncestorInfo(
            name=element.CachedName or "",
            automation_id=element.CachedAutomationId or "",
            control_type=self._control_type(element),
            class_name=element.CachedClassName or "",
        )

    def _control_type(self, element) -> str:
        control_type = element.CachedControlType
        return self._control_types.get(control_type, str(control_type))


def _runtime_id(element) -> list[int]:
    return [int(v) for v in (element.GetCachedPropertyValue(_RUNTIME_ID) or ())]
