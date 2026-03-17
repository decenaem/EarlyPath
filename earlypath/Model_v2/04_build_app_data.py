"""
Model_v2 wrapper for the operational app-data packaging step.

This keeps the new backend's model outputs isolated under Model_v2/ while
reusing the existing UI packaging logic, including normalized operational day
fields such as stay_days, edd_days_remaining, and suggested_edd.
"""

from __future__ import annotations

import importlib.util
import os


BASE_DIR = os.path.dirname(__file__)
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
PIPELINE_STEP = os.path.join(PROJECT_DIR, "pipeline", "04_build_app_data.py")

DATA_DIR = os.path.join(BASE_DIR, "data")
MODEL_DIR = os.path.join(BASE_DIR, "models")
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")

INPUT_PKL = os.path.join(DATA_DIR, "features_scored.pkl")
META_JSON = os.path.join(MODEL_DIR, "meta.json")
OUTPUT_JSON = os.path.join(FRONTEND_DIR, "app_data.json")


def load_pipeline_module():
    spec = importlib.util.spec_from_file_location("pipeline04_model_v2", PIPELINE_STEP)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load pipeline step: {PIPELINE_STEP}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    os.makedirs(FRONTEND_DIR, exist_ok=True)
    module = load_pipeline_module()
    module.INPUT_PKL = INPUT_PKL
    module.META_JSON = META_JSON
    module.FRONTEND_DIR = FRONTEND_DIR
    module.OUTPUT_JSON = OUTPUT_JSON
    module.main()


if __name__ == "__main__":
    main()
