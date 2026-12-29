from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np


@dataclass
class Gauge:


    name: str
    t: np.ndarray
    strain_pct: np.ndarray
    distance_mm: Optional[np.ndarray] = None
    complete: bool = True
    reason: str = ""
    read_error: Optional[str] = None
    wall_start: Optional[str] = None
    wall_end: Optional[str] = None
    n_rows_read: int = 0
    sample_dt_s: float = 0.0
    time_col: str = ""
    strain_col: str = ""


@dataclass
class StrainFile:
    sample_id: str
    path: str
    gauges: List[Gauge] = field(default_factory=list)
    log: List[str] = field(default_factory=list)


@dataclass
class StressSection:
    sample_id: str
    path: str
    t: np.ndarray
    t_raw: np.ndarray
    force_n: Optional[np.ndarray] = None
    stress_mpa: Optional[np.ndarray] = None
    stroke_mm: Optional[np.ndarray] = None
    area_mm2: Optional[float] = None
    clock: Dict[str, Any] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)
    log: List[str] = field(default_factory=list)


@dataclass
class StressFile:
    path: str
    sections: Dict[str, StressSection] = field(default_factory=dict)
    dims: Dict[str, Dict[str, float]] = field(default_factory=dict)
    summary_max_stress: Dict[str, float] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)
    log: List[str] = field(default_factory=list)
    clock_info: Dict[str, Any] = field(default_factory=dict)
