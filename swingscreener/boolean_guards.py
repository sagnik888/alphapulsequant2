"""Conservative flags for data-ingest paths; missing observations never mean True."""
from __future__ import annotations
import math
import numbers
import numpy as np


def confirmed_true(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {'true', 'yes', '1'}
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, numbers.Real) and not isinstance(value, bool):
        return math.isfinite(value) and value == 1
    return False
