"""Run c2puml directly from a source checkout."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
    from c2puml import main

    raise SystemExit(main())
