from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_VERSION = (PROJECT_ROOT / "VERSION").read_text(encoding="utf-8").strip()
DATA_DIR = Path(os.environ.get("SSS_DATA_DIR", PROJECT_ROOT / "data" / "raw"))
UPLOAD_DIR = Path(os.environ.get("SSS_UPLOAD_DIR", PROJECT_ROOT / "data" / "uploads"))
OUTPUT_DIR = Path(os.environ.get("SSS_OUTPUT_DIR", PROJECT_ROOT / "output"))
FRONTEND_DIR = PROJECT_ROOT / "frontend"


DEFAULT_GROUPS: Dict[str, List[str]] = {}

GROUP_COLORS: Dict[str, str] = {
    "原始": "#2563eb",
    "B组": "#dc2626",
    "C组": "#059669",
    "未分组": "#64748b",
}

DEFAULT_PARAMS: Dict[str, Any] = {

    "align_mode": "auto",
    "time_offset_s": 0.0,

    "strain_start_override_s": None,
    "stress_start_override_s": None,


    "align_overrides": {},
    "zero_baseline": True,

    "fusion": "median",
    "hampel_enabled": True,
    "hampel_window_s": 1.0,
    "hampel_sigma": 3.0,

    "strain_smoother": "savgol",
    "strain_window_s": 2.0,
    "strain_polyorder": 3,
    "strain_cutoff_hz": 1.0,
    "strain_order": 2,
    "strain_lambda": 1e5,

    "adaptive_enhance": True,
    "adaptive_enhance_target_pct": 0.0022,
    "adaptive_enhance_max_lambda": 3e6,

    "elastic_enhance": False,
    "elastic_enhance_cutoff_hz": 0.08,
    "elastic_enhance_order": 4,
    "elastic_enhance_blend": 0.15,

    "stress_smoother": "savgol",
    "stress_window_s": 1.5,
    "stress_polyorder": 3,
    "stress_cutoff_hz": 1.0,
    "stress_order": 2,
    "stress_lambda": 1e5,

    "modulus_mode": "auto",
    "modulus_window_pct": 0.4,
    "modulus_auto_min_pct": 0.05,
    "modulus_auto_max_pct": 2.0,
    "modulus_auto_r2_min": 0.985,
    "modulus_strain_min_pct": 0.2,
    "modulus_strain_max_pct": 1.0,
    "modulus_stress_min_mpa": None,
    "modulus_stress_max_mpa": None,


    "modulus_overrides": {},
    "yield_offset_pct": 0.2,
    "toe_correction": False,
    "fit_model": False,

    "sample_dimensions": {},
    "area_override_mm2": None,
}

ALIGN_MODES: Dict[str, str] = {
    "auto": "自动仿射对齐（起载点→0，失稳点→试验结束）",
    "end": "终点锚定（失稳点对齐试验结束，仅平移）",
    "onset": "起点锚定（起载点对齐试验开始，仅平移）",
    "load": "载荷起点对齐（应变起点→载荷上升起点，失稳点→试验结束）",
    "manual": "手动偏移（不自动锚定，按时间偏移平移）",
}

SMOOTHER_LABELS: Dict[str, str] = {
    "savgol": "Savitzky–Golay（保形零相位）",
    "butter": "Butterworth 低通（filtfilt 零相位）",
    "moving": "滑动平均（居中）",
    "gaussian": "高斯平滑",
    "whittaker": "Whittaker 惩罚最小二乘",
    "none": "不平滑（仅去毛刺）",
}


def merge_params(overrides: Dict[str, Any] | None) -> Dict[str, Any]:
    params = dict(DEFAULT_PARAMS)
    if overrides:
        for k, v in overrides.items():
            if k not in params:
                continue
            if v is None and params[k] is not None:

                if k == "area_override_mm2":
                    params[k] = None
                    continue
            params[k] = v

    try:
        params["time_offset_s"] = float(params.get("time_offset_s", 0.0) or 0.0)
    except (TypeError, ValueError):
        params["time_offset_s"] = 0.0
    for key in ("strain_start_override_s", "stress_start_override_s"):
        raw = params.get(key)
        if raw in (None, "", "null", "None"):
            params[key] = None
        else:
            try:
                params[key] = float(raw)
            except (TypeError, ValueError):
                params[key] = None
    if params.get("area_override_mm2") in ("", 0, "0"):
        params["area_override_mm2"] = None
    if params.get("area_override_mm2") is not None:
        try:
            v = float(params["area_override_mm2"])
            params["area_override_mm2"] = v if v > 0 else None
        except (TypeError, ValueError):
            params["area_override_mm2"] = None

    raw_overrides = params.get("modulus_overrides")
    clean_overrides: Dict[str, Dict[str, float]] = {}
    if isinstance(raw_overrides, dict):
        for sid, ov in raw_overrides.items():
            if not isinstance(ov, dict):
                continue
            try:
                lo = float(ov.get("min_pct"))
                hi = float(ov.get("max_pct"))
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(lo) and math.isfinite(hi)):
                continue
            if lo < 0 or hi <= lo:
                continue
            item = {"min_pct": lo, "max_pct": hi}


            s_lo_raw = ov.get("min_stress_mpa")
            s_hi_raw = ov.get("max_stress_mpa")
            if s_lo_raw is not None or s_hi_raw is not None:
                try:
                    s_lo = float(s_lo_raw)
                    s_hi = float(s_hi_raw)
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(s_lo) and math.isfinite(s_hi)) or s_hi <= s_lo:
                    continue
                item["min_stress_mpa"] = s_lo
                item["max_stress_mpa"] = s_hi
            clean_overrides[str(sid)] = item
    params["modulus_overrides"] = clean_overrides

    raw_align = params.get("align_overrides")
    clean_align: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw_align, dict):
        for sid, ov in raw_align.items():
            if not isinstance(ov, dict):
                continue
            item: Dict[str, Any] = {}
            mode = ov.get("align_mode")
            if isinstance(mode, str) and mode in ALIGN_MODES:
                item["align_mode"] = mode
            if "time_offset_s" in ov:
                try:
                    v = float(ov.get("time_offset_s"))
                    if math.isfinite(v):
                        item["time_offset_s"] = v
                except (TypeError, ValueError):
                    pass
            for key in ("strain_start_override_s", "stress_start_override_s"):
                if key not in ov:
                    continue
                val = ov.get(key)
                if val in (None, "", "null", "None"):
                    item[key] = None
                else:
                    try:
                        v = float(val)
                        if math.isfinite(v):
                            item[key] = v
                    except (TypeError, ValueError):
                        pass
            if item:
                clean_align[str(sid)] = item
    params["align_overrides"] = clean_align

    for key in ("modulus_stress_min_mpa", "modulus_stress_max_mpa"):
        val = params.get(key)
        if val in (None, "", "null", "None"):
            params[key] = None
        else:
            try:
                params[key] = float(val)
            except (TypeError, ValueError):
                params[key] = None

    raw_dims = params.get("sample_dimensions")
    clean_dims: Dict[str, Dict[str, float]] = {}
    if isinstance(raw_dims, dict):
        for sid, dim in raw_dims.items():
            if not isinstance(dim, dict):
                continue
            try:
                length = float(dim.get("length_mm"))
                width = float(dim.get("width_mm"))
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(length) and math.isfinite(width)) or length <= 0 or width <= 0:
                continue
            clean_dims[str(sid)] = {"length_mm": length, "width_mm": width}
    params["sample_dimensions"] = clean_dims
    return params
