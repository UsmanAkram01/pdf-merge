"""Remove Windows' "downloaded from the internet" mark from the app's own DLLs.

A zip downloaded with a browser and unpacked with Windows' "Extract All" marks every file (a Zone.Identifier
stream). .NET then refuses to load Python.Runtime.dll and the window can't start ("Failed to resolve
Python.Runtime.Loader.Initialize"). This does what right-click > Properties > Unblock does, only for .dll files
inside the app's own folder. File contents are never changed; links/junctions are never followed."""
import logging
import os
from pathlib import Path


def unblock_dlls(root: Path) -> int:
    """Delete the Zone.Identifier stream of every .dll under root. Returns how many were removed. Never raises."""
    removed = 0
    try:
        for folder, _dirs, files in os.walk(root, followlinks=False):
            for name in files:
                if not name.lower().endswith(".dll"):
                    continue
                stream = os.path.join(folder, name) + ":Zone.Identifier"
                try:
                    os.remove(stream)
                    removed += 1
                except FileNotFoundError:
                    pass
                except OSError as e:  # read-only folder, locked file: the startup error message explains it
                    logging.warning("couldn't unblock %s: %s", name, e)
    except Exception:
        logging.exception("unblocking the app's DLLs failed")
    return removed
