"""Platform dispatch. Imports HotkeyListener / Paster / Tray from the
appropriate module based on sys.platform.

Backends:
  darwin  → _macos.py    (Quartz + rumps)         — shipped
  win32   → _windows.py  (pynput + pystray)       — TODO, see ROADMAP.md
  linux   → _linux.py    (pynput + pystray, X11)  — TODO, see ROADMAP.md
"""

import sys

if sys.platform == "darwin":
    from ._macos import HotkeyListener, KeyTyper, Paster, Tray, open_file
elif sys.platform == "win32":
    from ._windows import (  # type: ignore[no-redef]
        HotkeyListener,
        KeyTyper,
        Paster,
        Tray,
        open_file,
    )
elif sys.platform.startswith("linux"):
    from ._linux import HotkeyListener, KeyTyper, Paster, Tray, open_file  # type: ignore[no-redef]
else:
    raise RuntimeError(f"Platform {sys.platform!r} is not supported yet. See ROADMAP.md.")

__all__ = ["HotkeyListener", "KeyTyper", "Paster", "Tray", "open_file"]
