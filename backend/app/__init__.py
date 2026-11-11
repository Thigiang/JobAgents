"""JobAgents website backend (FastAPI).

The job engine lives one folder up, in ../jobagent, and is shared with the command-line tool.
Adding the project root to Python's import path lets this package `import jobagent` directly.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
