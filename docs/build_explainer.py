"""Compatibility entry point: rebuild only the archived SQLite baseline, never the EverOS guide."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("build_legacy_explainer.py")), run_name="__main__")
