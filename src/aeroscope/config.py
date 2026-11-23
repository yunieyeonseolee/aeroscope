from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, field_validator

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "aeroscope.yaml"


class ConfigError(ValueError):
    pass


class Window(BaseModel):
    first_month: str
    last_month: str

    @field_validator("first_month", "last_month")
    @classmethod
    def _m(cls, v: str) -> str:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", v):
            raise ValueError("months look like YYYY-MM")
        return v


class Bts(BaseModel):
    url_template: str
    raw_dir: str


class Faa(BaseModel):
    url: str
    raw_dir: str


class Validation(BaseModel):
    max_distance_mi: int = 6000
    cause_sum_tolerance_min: int = 1


class Reporting(BaseModel):
    min_flights_for_ranking: int = 500
    top_n: int = 50


class Carrier(BaseModel):
    name: str
    type: str


class AeroConfig(BaseModel):
    window: Window
    bts: Bts
    faa: Faa
    validation: Validation = Validation()
    reporting: Reporting = Reporting()
    carriers: dict[str, Carrier]

    def months(self) -> list[date]:
        y, m = map(int, self.window.first_month.split("-"))
        ly, lm = map(int, self.window.last_month.split("-"))
        if (y, m) > (ly, lm):
            raise ConfigError("window.first_month is after window.last_month")
        out = []
        while (y, m) <= (ly, lm):
            out.append(date(y, m, 1))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return out

    def bts_url(self, month: date) -> str:
        return self.bts.url_template.format(year=month.year, month=month.month)

    def bts_path(self, month: date) -> Path:
        return ROOT / self.bts.raw_dir / f"bts_ontime_{month:%Y_%m}.zip"


def load_config(path: str | Path = DEFAULT_CONFIG) -> AeroConfig:
    try:
        return AeroConfig.model_validate(yaml.safe_load(Path(path).read_text()))
    except FileNotFoundError as exc:
        raise ConfigError(f"config not found: {path}") from exc
    except ValueError as exc:
        raise ConfigError(f"invalid config {path}: {exc}") from exc
