"""Desktop shell: a client of the kernel that speaks only operations.

`KernelService` is the whole editor API (state + dispatch + undo/redo +
named edit builders) as plain Python; `server.py` is a thin HTTP adapter
over it; `static/` is the timeline UI. A native wrapper (Tauri) would
embed the same UI and call the same service — nothing here assumes the
browser.
"""

from .service import KernelService, ServiceError

__all__ = ["KernelService", "ServiceError"]
