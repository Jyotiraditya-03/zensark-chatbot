# Makes backend/'s flat-import style (`import rag_chain`, `from router...`)
# work from tests without a package prefix, matching how api.py itself
# imports (sys.path.append(this file's parent) at the top of api.py).
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
