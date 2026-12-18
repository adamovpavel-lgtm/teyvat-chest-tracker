from __future__ import annotations

import sys
from pathlib import Path

# Ensure workspace root is on sys.path when launched directly
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.gui import ChestTrackerApp


def main() -> None:
    app = ChestTrackerApp()
    app.run()


if __name__ == "__main__":
    main()
