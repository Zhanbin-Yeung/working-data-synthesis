"""Paths, the settings file (configs/*.yaml) and the keys in .env."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(os.environ.get("DATASYN_ROOT", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"            # nothing under it is in git
RAW = DATA / "raw"              # downloads: O*NET tables, skill documents
CACHE = DATA / "cache"          # cached model calls


def load_config(path: Path) -> dict:
    return yaml.safe_load(Path(path).read_text())


def soc_codes(cfg: dict) -> list[str]:
    """Every O*NET occupation code under the settings' occupation groups (prefixes of O*NET-SOC codes)."""
    codes = pd.read_csv(ROOT / cfg["onet"]["file"], usecols=["O*NET-SOC Code"])["O*NET-SOC Code"].unique()
    return sorted(c for c in codes if c.startswith(tuple(cfg["occupation_groups"])))


def price(cfg: dict, model: str) -> dict:
    """A model's prices in USD per million tokens (input, output, cache_write, cache_read). A model the settings do
    not list is priced as the default model for single calls."""
    prices = cfg["prices_per_mtok"]
    return prices.get(model) or prices[cfg["llm"]["model"]]


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines of .env into the environment; a variable that is already set is left alone."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key, value.strip().strip("'\""))


_load_dotenv()
