from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np


def detect_stress_start(t: np.ndarray, sigma: np.ndarray, fs: Optional[float] = None) -> Dict[str, Any]:


    t_arr = np.asarray(t, dtype=float)
    y_arr = np.asarray(sigma, dtype=float)
    info: Dict[str, Any] = {
        "detected": False,
        "start_s": float(t_arr[0]) if len(t_arr) else 0.0,
        "start_idx": 0,
        "baseline_mpa": None,
        "threshold_mpa": None,
        "noise_mpa": None,
        "run_samples": None,
        "fs_hz": None,
    }
    valid = np.isfinite(t_arr) & np.isfinite(y_arr)
    t_arr = t_arr[valid]
    y_arr = y_arr[valid]
    n = len(t_arr)
    if n < 20:
        return info
    if fs is None:
        dt = np.diff(t_arr)
        fs = float(1.0 / np.median(dt[dt > 0])) if np.any(dt > 0) else 10.0
    fs = float(max(1.0, min(float(fs), 500.0)))
    base_k = int(max(5, min(n // 4, int(round(fs * 1.0)) + 1)))
    base = float(np.median(y_arr[:base_k]))
    diff_n = max(10, min(n - 1, max(20, 2 * base_k)))
    dy = np.diff(y_arr[: diff_n + 1])
    noise = float(1.4826 * np.median(np.abs(dy - np.median(dy)))) if len(dy) else 0.0
    rng = float(np.nanmax(y_arr) - np.nanmin(y_arr))
    threshold = float(max(6.0 * noise, 0.002 * rng))
    run = int(max(3, min(n // 4, int(round(fs * 0.8)))))
    found = None
    if rng > 0 and threshold > 0:
        for i in range(base_k, max(base_k, n - run) + 1):
            if np.all(y_arr[i:i + run] > base + threshold):
                found = i
                break
    info.update({
        "baseline_mpa": base,
        "threshold_mpa": threshold,
        "noise_mpa": noise,
        "run_samples": run,
        "fs_hz": fs,
    })
    if found is not None:
        info.update({"detected": True, "start_idx": int(found), "start_s": float(t_arr[found])})
    return info


def _linear_fit(
    e_pct: np.ndarray,
    sigma: np.ndarray,
    e_min: float,
    e_max: float,
    s_min: Optional[float] = None,
    s_max: Optional[float] = None,
) -> Optional[Dict[str, float]]:
    m = (e_pct >= e_min) & (e_pct <= e_max) & np.isfinite(sigma) & np.isfinite(e_pct)


    if s_min is not None:
        m &= sigma >= float(s_min)
    if s_max is not None:
        m &= sigma <= float(s_max)
    n = int(m.sum())
    if n < 6:
        return None
    x = e_pct[m] / 100.0
    y = sigma[m]
    A = np.vstack([x, np.ones_like(x)]).T
    try:
        slope, intercept = np.linalg.lstsq(A, y, rcond=None)[0]
    except np.linalg.LinAlgError:
        return None
    yhat = slope * x + intercept
    ss_res = float(np.sum((y - yhat) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return {
        "slope_mpa": float(slope),
        "intercept_mpa": float(intercept),
        "r2": float(r2),
        "e_min_pct": float(e_min),
        "e_max_pct": float(e_max),
        "s_min_mpa": None if s_min is None else float(s_min),
        "s_max_mpa": None if s_max is None else float(s_max),


        "used_e_min_pct": float(np.min(e_pct[m])),
        "used_e_max_pct": float(np.max(e_pct[m])),
        "used_s_min_mpa": float(np.min(y)),
        "used_s_max_mpa": float(np.max(y)),
        "n_points": n,
        "zero_strain_pct": float(-intercept / slope * 100.0) if slope != 0 else float("nan"),
    }


def auto_elastic_fit(e_pct: np.ndarray, sigma: np.ndarray, params: Dict[str, Any]) -> Optional[Dict[str, float]]:
    e_max_data = float(np.nanmax(e_pct)) if len(e_pct) else 0.0
    width = float(params.get("modulus_window_pct", 0.4))
    lo = float(params.get("modulus_auto_min_pct", 0.05))
    hi = float(min(params.get("modulus_auto_max_pct", 2.0), max(lo + width, e_max_data * 0.9)))
    if e_max_data < 0.2:
        return None
    cands: List[Dict[str, float]] = []
    start = lo
    while start + width <= hi + 1e-9:
        f = _linear_fit(e_pct, sigma, start, start + width)
        if f is not None and f["slope_mpa"] > 0:
            cands.append(f)
        start += 0.05
    if not cands:

        f = _linear_fit(e_pct, sigma, 0.0, min(2.0, e_max_data))
        return f


    r2_min = float(params.get("modulus_auto_r2_min", 0.985))
    good = [c for c in cands if c["r2"] >= r2_min]
    if not good:
        max_r2 = max(c["r2"] for c in cands)
        good = [c for c in cands if c["r2"] >= max(max_r2 - 0.01, 0.9)]
    best = max(good, key=lambda c: (c["slope_mpa"], c["r2"]))
    best["method"] = "auto (max slope with R²≥%.3f)" % r2_min
    return best


def elastic_modulus(e_pct: np.ndarray, sigma: np.ndarray, params: Dict[str, Any]) -> Optional[Dict[str, float]]:
    mode = str(params.get("modulus_mode", "auto")).lower()
    if mode == "manual":
        def _optional_float(key: str) -> Optional[float]:
            val = params.get(key)
            if val in (None, "", "null", "None"):
                return None
            try:
                return float(val)
            except (TypeError, ValueError):
                return None

        f = _linear_fit(
            e_pct, sigma,
            float(params.get("modulus_strain_min_pct", 0.2)),
            float(params.get("modulus_strain_max_pct", 1.0)),
            _optional_float("modulus_stress_min_mpa"),
            _optional_float("modulus_stress_max_mpa"),
        )
        if f is not None:
            f["method"] = "manual"
        return f
    return auto_elastic_fit(e_pct, sigma, params)


def offset_yield(
    e_pct: np.ndarray,
    sigma: np.ndarray,
    E_mpa: float,
    offset_pct: float = 0.2,
    zero_strain_pct: float = 0.0,
    start_pct: Optional[float] = None,
) -> Optional[Tuple[float, float]]:


    if not E_mpa or E_mpa <= 0:
        return None
    e_eff = e_pct - zero_strain_pct
    lower = offset_pct
    if start_pct is not None and np.isfinite(start_pct):
        lower = max(lower, float(start_pct) - zero_strain_pct)
    m = np.isfinite(e_pct) & np.isfinite(sigma) & (e_eff >= lower)
    if not m.any():
        return None
    idx = np.where(m)[0]
    line = E_mpa * ((e_eff - offset_pct) / 100.0)
    diff = sigma - line

    for a, b in zip(idx[:-1], idx[1:]):
        if diff[a] > 0 and diff[b] <= 0:
            denom = diff[a] - diff[b]
            t = float(diff[a] / denom) if denom != 0 else 0.0
            ey = float(e_pct[a] + t * (e_pct[b] - e_pct[a]))
            sy = float(sigma[a] + t * (sigma[b] - sigma[a]))
            return sy, ey


    for k in range(1, len(idx)):
        a, b = idx[k - 1], idx[k]
        if diff[a] <= 0 and diff[b] > 0:

            for a2, b2 in zip(idx[k:-1], idx[k + 1:]):
                if diff[a2] > 0 and diff[b2] <= 0:
                    denom = diff[a2] - diff[b2]
                    t = float(diff[a2] / denom) if denom != 0 else 0.0
                    ey = float(e_pct[a2] + t * (e_pct[b2] - e_pct[a2]))
                    sy = float(sigma[a2] + t * (sigma[b2] - sigma[a2]))
                    return sy, ey
            break
    return None


def true_values(stress_mpa: Optional[float], e_comp_pct: Optional[float]) -> Tuple[Optional[float], Optional[float]]:

    if stress_mpa is None or e_comp_pct is None or not np.isfinite(stress_mpa) or not np.isfinite(e_comp_pct):
        return None, None
    e = e_comp_pct / 100.0
    if not (0 <= e < 0.99):
        return None, None
    return float(stress_mpa * (1.0 - e)), float(-np.log(1.0 - e) * 100.0)


def curve_metrics(
    time: np.ndarray,
    stress: np.ndarray,
    e_pct: np.ndarray,
    params: Dict[str, Any],
    raw_stress: Optional[np.ndarray] = None,
    raw_e_pct: Optional[np.ndarray] = None,
    strain_pass: str = "smoothed",
) -> Dict[str, Any]:

    out: Dict[str, Any] = {}
    valid = np.isfinite(time) & np.isfinite(stress) & np.isfinite(e_pct)
    if valid.sum() < 10:
        return {"error": "有效数据不足，无法提取指标"}
    t = time[valid]
    s = stress[valid]
    e = e_pct[valid]

    fit = elastic_modulus(e, s, params)
    if fit is None or not np.isfinite(fit["slope_mpa"]) or fit["slope_mpa"] <= 0:
        out["E_GPa"] = None
        out["elastic_fit"] = fit
    else:
        out["E_GPa"] = float(fit["slope_mpa"] / 1000.0)
        out["elastic_fit"] = fit

    E_mpa = fit["slope_mpa"] if fit is not None else None
    zero_pct = float(fit["zero_strain_pct"]) if (fit is not None and np.isfinite(fit.get("zero_strain_pct", np.nan))) else 0.0
    offset_pct = float(params.get("yield_offset_pct", 0.2))
    if E_mpa and E_mpa > 0:
        start_pct = fit.get("e_max_pct") if fit is not None else None
        y = offset_yield(e, s, E_mpa, offset_pct, zero_pct, start_pct=start_pct)
    else:
        y = None
    if y is not None:
        out["Rp02_MPa"] = float(y[0])
        out["Rp02_strain_pct"] = float(y[1])
    else:
        out["Rp02_MPa"] = None
        out["Rp02_strain_pct"] = None

    ipk = int(np.argmax(s))
    out["peak_stress_MPa"] = float(s[ipk])
    out["peak_strain_pct"] = float(e[ipk])
    out["peak_time_s"] = float(t[ipk])
    true_s, true_e = true_values(out["peak_stress_MPa"], out["peak_strain_pct"])
    out["true_peak_stress_MPa"] = true_s
    out["true_peak_strain_pct"] = true_e
    out["end_stress_MPa"] = float(s[-1])
    out["end_strain_pct"] = float(e[-1])
    out["max_strain_pct"] = float(np.max(e))

    if raw_stress is not None and np.isfinite(raw_stress).any():
        out["raw_peak_stress_MPa"] = float(np.nanmax(raw_stress))
    else:
        out["raw_peak_stress_MPa"] = None
    if raw_e_pct is not None and np.isfinite(raw_e_pct).any():
        out["raw_max_strain_pct"] = float(np.nanmax(raw_e_pct))
    else:
        out["raw_max_strain_pct"] = None
    out["toe_offset_pct"] = zero_pct
    out["strain_axis"] = strain_pass
    return out


def shift_yield_curve(e_pct: np.ndarray, stress: np.ndarray, params: Dict[str, Any]) -> Tuple[np.ndarray, Optional[Dict[str, float]]]:

    fit = elastic_modulus(e_pct, stress, params)
    if fit is None or not np.isfinite(fit.get("zero_strain_pct", np.nan)):
        return e_pct, None
    shift = float(fit["zero_strain_pct"])
    return e_pct - shift, fit


GROUP_METRIC_KEYS = [
    ("E_GPa", "弹性模量 E (GPa)"),
    ("Rp02_MPa", "规定塑性压缩强度 Rp0.2 (MPa)"),
    ("peak_stress_MPa", "峰值应力 σmax (MPa)"),
    ("peak_strain_pct", "峰值应力对应应变 (%)"),
    ("end_strain_pct", "终止应变 (%)"),
    ("true_peak_stress_MPa", "峰值真应力 (MPa)"),
    ("true_peak_strain_pct", "峰值真应变 (%)"),
]


def summarize_group(samples: List[Dict[str, Any]]) -> Dict[str, Any]:

    table: Dict[str, Any] = {}
    for key, label in GROUP_METRIC_KEYS:
        vals = []
        for s in samples:
            m = (s.get("metrics") or {}).get(key)
            if m is not None and isinstance(m, (int, float, np.floating)) and np.isfinite(m):
                vals.append(float(m))
        arr = np.asarray(vals, dtype=float)
        table[key] = {
            "label": label,
            "n": int(len(arr)),
            "mean": float(np.mean(arr)) if len(arr) else None,
            "std": float(np.std(arr, ddof=1)) if len(arr) > 1 else None,
            "min": float(np.min(arr)) if len(arr) else None,
            "max": float(np.max(arr)) if len(arr) else None,
            "values": [float(v) for v in arr],
        }
    return table
