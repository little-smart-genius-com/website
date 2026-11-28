"""Les tests importent les modules de scripts/ (image_reserve) sans installer le projet."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
