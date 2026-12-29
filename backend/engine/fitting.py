from __future__ import annotations

from typing import Any, Dict, Optional

import numpy as np


def fit_ramberg_osgood(
    e_pct: np.ndarray,
    sigma_mpa: np.ndarray,
    E_mpa: Optional[float] = None,
    e_max_pct: Optional[float] = None,
) -> Optional[Dict[str, Any]]:


    from scipy.optimize import least_squares

    e = np.asarray(e_pct, dtype=float)
    s = np.asarray(sigma_mpa, dtype=float)
    m = np.isfinite(e) & np.isfinite(s) & (e > 0.02)
    if e_max_pct is not None:
        m &= e <= float(e_max_pct)
    e = e[m]
    s = s[m]
    if len(e) < 20:
        return None
    ef = e / 100.0
    E0 = float(E_mpa) if E_mpa and E_mpa > 0 else max(1e3, float(np.nanmax(s) / max(ef.max(), 1e-4)))
    sig_peak = float(np.nanmax(s))
    n0 = 8.0
    sig0 = min(sig_peak * 0.85, 1600.0)

    def model(p):
        E_, sig_, n_ = p
        return s / E_ + 0.002 * np.power(np.maximum(s / sig_, 1e-9), n_)

    def resid(p):
        return (model(p) - ef) * 1e4

    try:
        res = least_squares(
            resid,
            x0=[E0, sig0, n0],
            bounds=([0.2 * E0, 0.2 * sig_peak, 1.0], [3.0 * E0, 2.0 * sig_peak, 40.0]),
            max_nfev=400,
        )
    except Exception:
        return None
    E_, sig_, n_ = [float(v) for v in res.x]
    pred_ef = model(res.x)

    ss_res = float(np.sum((pred_ef - ef) ** 2))
    ss_tot = float(np.sum((ef - np.mean(ef)) ** 2))
    r2_strain = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")

    grid_sig = np.linspace(0.0, max(sig_peak * 1.05, sig_), 800)
    grid_ef = grid_sig / E_ + 0.002 * np.power(np.maximum(grid_sig / sig_, 1e-9), n_)
    pred_s = np.interp(ef, grid_ef, grid_sig)
    ss_res_s = float(np.sum((pred_s - s) ** 2))
    ss_tot_s = float(np.sum((s - np.mean(s)) ** 2))
    r2_stress = 1.0 - ss_res_s / ss_tot_s if ss_tot_s > 0 else float("nan")
    return {
        "model": "Ramberg-Osgood",
        "equation": "eps = sigma/E + 0.002*(sigma/Rp02)^n",
        "E_MPa": E_,
        "E_GPa": E_ / 1000.0,
        "Rp02_MPa": sig_,
        "n": n_,
        "r2_stress": float(r2_stress),
        "r2_strain": float(r2_strain),
        "e_max_pct": float(np.max(e)),
        "stress_max_MPa": sig_peak,
        "n_points": int(len(e)),
    }
