"""The steps of the training pipeline (dvc.yaml), one file each: collect, split, prepare, train,
evaluate. Each reads and writes files in the `work` folder of configs/config.yaml.
"""
from pathlib import Path

import hydra

ROOT = Path(__file__).resolve().parents[3]

# Gives a step its settings from configs/.
stage = hydra.main(version_base="1.3", config_path=str(ROOT / "configs"), config_name="config")
