"""Tests for common/config.py."""
from common.config import load_config


def test_load_config_has_the_sections_the_pipeline_needs():
    cfg = load_config()
    for section in ["countries", "dach", "legal_forms", "industry_groups"]:
        assert section in cfg, f"config.yaml is missing '{section}'"
    assert cfg["dach"] == ["DE", "AT", "CH"]
    assert cfg["countries"]["österreich"] == "AT"   # umlauts survive the UTF-8 read
