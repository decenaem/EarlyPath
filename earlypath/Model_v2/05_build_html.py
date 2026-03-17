"""
Model_v2 wrapper for the HTML build step.

It reuses the existing frontend/template logic while reading Model_v2's
app_data.json and writing an isolated HTML output under Model_v2/frontend.
"""

from __future__ import annotations

import importlib.util
import os


BASE_DIR = os.path.dirname(__file__)
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
PIPELINE_STEP = os.path.join(PROJECT_DIR, "pipeline", "05_build_html.py")

FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
DATA_JSON = os.path.join(FRONTEND_DIR, "app_data.json")
OUTPUT_HTML = os.path.join(FRONTEND_DIR, "earlypath.html")


def load_pipeline_module():
    spec = importlib.util.spec_from_file_location("pipeline05_model_v2", PIPELINE_STEP)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load pipeline step: {PIPELINE_STEP}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    os.makedirs(FRONTEND_DIR, exist_ok=True)
    module = load_pipeline_module()
    module.FRONTEND_DIR = FRONTEND_DIR
    module.DATA_JSON = DATA_JSON
    module.OUTPUT_HTML = OUTPUT_HTML
    module.main()


if __name__ == "__main__":
    main()
