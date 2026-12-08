"""Load the business rules from config.yaml."""
from pathlib import Path

import yaml

# The project root: this file is common/config.py, so go up two levels.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config.yaml"


def load_config(path: Path = DEFAULT_CONFIG) -> dict:
    """Read config.yaml and return it as a dict. Call once at startup and pass it on."""
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)
