"""Read-only: print visible windows and the Claude-window match rule."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pcbridge import config
from pcbridge.backends.windows import WindowsBackend

cfg = config.load(None)
b = WindowsBackend(cfg)
for w in b.list_windows():
    print(repr(w.cls), repr(w.title[:70]))
print("match rule:", cfg.hotkeys.window_class, repr(cfg.hotkeys.window_title_match))
