"""Loads the node folder as the throwaway package "smstyle", so the style modules' relative imports work without ComfyUI."""
import sys
import types
from pathlib import Path

if "smstyle" not in sys.modules:
    package = types.ModuleType("smstyle")
    package.__path__ = [str(Path(__file__).resolve().parents[1])]
    sys.modules["smstyle"] = package
