"""Load calc_specs.yaml into typed calculator specs."""

from functools import lru_cache
from pathlib import Path

import yaml

from calculation.schemas import CalculationSpecs

CALCULATION_SPECS_PATH = Path(__file__).parent / "calc_specs.yaml"


@lru_cache
def load_calculation_specs() -> CalculationSpecs:
    raw_specs = yaml.safe_load(CALCULATION_SPECS_PATH.read_text(encoding="utf-8"))

    not_calculable = raw_specs.pop("not_calculable")

    return CalculationSpecs(calculators=raw_specs, not_calculable=not_calculable)
