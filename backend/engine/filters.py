from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import butter, savgol_filter, sosfiltfilt


def _odd(n: int, minimum: int = 3) -> int:
    n = int(round(n))
    if n < minimum:
        n = minimum
    if n % 2 == 0:
        n += 1
    return n


def hampel_filter(x: np.ndarray, window: int = 11, n_sigma: float = 3.0) -> Tuple[np.ndarray, np.ndarray]:


    x = np.asarray(x, dtype=float)
    valid = np.isfinite(x)
    out = x.copy()
    mask = np.zeros(len(x), dtype=bool)
    if valid.sum() < 5:
        return out, mask
    w = _odd(window, 3)
    half = w // 2

    xf = np.where(valid, x, np.nanmedian(x))
    xp = np.pad(xf, half, mode="edge")
    sw = np.lib.stride_tricks.sliding_window_view(xp, w)
    med = np.median(sw, axis=1)
    mad = np.median(np.abs(sw - med[:, None]), axis=1)
    scale = 1.4826 * mad
    floor = 1e-9
    bad = (np.abs(xf - med) > np.maximum(n_sigma * scale, floor)) & valid
    out[bad] = med[bad]
    mask[bad] = True
    return out, mask


def _savgol(x: np.ndarray, fs: float, window_s: float, polyorder: int) -> np.ndarray:
    n = len(x)
    if n < 5:
        return x.copy()
    w = _odd(max(5, window_s * fs))
    w = min(w, n if n % 2 == 1 else n - 1)
    p = int(max(1, min(polyorder, w - 2)))
    if w < 3:
        return x.copy()
    return savgol_filter(x, w, p, mode="interp")


def _butter(x: np.ndarray, fs: float, cutoff_hz: float, order: int) -> np.ndarray:
    n = len(x)
    if n < 16:
        return x.copy()
    nyq = 0.5 * fs
    cut = float(min(max(cutoff_hz, 1e-4), 0.45 * fs))
    order = int(max(1, min(order, 6)))
    sos = butter(order, cut / nyq, btype="low", output="sos")
    padlen = min(3 * (2 * len(sos) + 1), n - 1)
    try:
        return sosfiltfilt(sos, x, padlen=padlen)
    except ValueError:
        return _savgol(x, fs, 2.0, 3)


def _moving(x: np.ndarray, fs: float, window_s: float) -> np.ndarray:
    n = len(x)
    w = _odd(max(3, window_s * fs), 3)
    w = min(w, n if n % 2 == 1 else n - 1)
    if w < 3:
        return x.copy()
    half = w // 2
    xp = np.pad(x, half, mode="reflect")
    kernel = np.ones(w) / w
    return np.convolve(xp, kernel, mode="valid")


def _gaussian(x: np.ndarray, fs: float, window_s: float) -> np.ndarray:
    sigma = max(0.5, window_s * fs / 4.0)
    return gaussian_filter1d(x, sigma=sigma, mode="nearest")


def _whittaker(x: np.ndarray, lam: float) -> np.ndarray:

    from scipy import sparse
    from scipy.sparse.linalg import spsolve

    n = len(x)
    if n < 5:
        return x.copy()
    lam = float(max(lam, 0.0))
    if lam <= 0:
        return x.copy()
    e = sparse.eye(n, format="csc")
    d = sparse.diags([1.0, -2.0, 1.0], [0, 1, 2], shape=(n - 2, n), format="csc")
    try:
        z = spsolve(e + lam * (d.T @ d), x)
        return np.asarray(z, dtype=float)
    except Exception:
        return x.copy()


def smooth_signal(
    x: np.ndarray,
    fs: float,
    method: str = "savgol",
    window_s: float = 2.0,
    polyorder: int = 3,
    cutoff_hz: float = 1.0,
    order: int = 2,
    whittaker_lambda: float = 1e5,
) -> np.ndarray:

    x = np.asarray(x, dtype=float)
    method = (method or "none").lower()
    if method in ("none", "raw", ""):
        return x.copy()
    valid = np.isfinite(x)
    if valid.sum() < 5:
        return x.copy()

    idx = np.where(valid)[0]
    contiguous = np.all(np.diff(idx) == 1)
    if contiguous:
        y = x.copy()
        seg = y[idx[0]: idx[-1] + 1]
        y[idx[0]: idx[-1] + 1] = _dispatch(seg, fs, method, window_s, polyorder, cutoff_hz, order, whittaker_lambda)
        return y

    y = x.copy()
    start = None
    for i in range(len(x) + 1):
        is_valid = i < len(x) and valid[i]
        if is_valid and start is None:
            start = i
        elif not is_valid and start is not None:
            seg = x[start:i]
            if len(seg) >= 5:
                y[start:i] = _dispatch(seg, fs, method, window_s, polyorder, cutoff_hz, order, whittaker_lambda)
            start = None
    return y


def _dispatch(seg, fs, method, window_s, polyorder, cutoff_hz, order, lam):
    if method == "savgol":
        return _savgol(seg, fs, window_s, polyorder)
    if method == "butter":
        return _butter(seg, fs, cutoff_hz, order)
    if method in ("moving", "moving_average", "mean"):
        return _moving(seg, fs, window_s)
    if method in ("gaussian", "gauss"):
        return _gaussian(seg, fs, window_s)
    if method in ("whittaker", "penalized"):
        return _whittaker(seg, lam)
    raise ValueError(f"未知平滑方法: {method}")


def roughness(x: np.ndarray) -> float:

    x = np.asarray(x, dtype=float)
    d = np.diff(x)
    d = d[np.isfinite(d)]
    if len(d) < 3:
        return 0.0
    return float(np.std(d) / np.sqrt(2.0))


def lowfreq_wiggle_rms(x: np.ndarray, fs: float = 10.0, low_hz: float = 0.05, high_hz: float = 0.8) -> float:


    arr = np.asarray(x, dtype=float)
    finite = np.isfinite(arr)
    if finite.sum() < 30 or len(arr) < int(fs * 2):
        return 0.0
    idx = np.arange(len(arr))
    xm = np.interp(idx, idx[finite], arr[finite])
    nyq = 0.5 * fs
    hi = float(min(high_hz, nyq * 0.9))
    lo = float(max(low_hz, 1e-3))
    if hi <= lo:
        return 0.0
    try:
        sos = butter(2, [lo / nyq, hi / nyq], btype="bandpass", output="sos")
        padlen = min(3 * (2 * sos.shape[0] + 1), len(xm) - 1)
        y = sosfiltfilt(sos, xm, padlen=padlen)
        return float(np.sqrt(np.mean(y[finite] ** 2)))
    except Exception:
        return 0.0


def smooth_series(
    x: np.ndarray,
    fs: float,
    params: Dict[str, Any],
    prefix: str = "strain",
    hampel_window_s: float = 1.0,
    hampel_sigma: float = 3.0,
    hampel_enabled: bool = True,
) -> Dict[str, Any]:

    x = np.asarray(x, dtype=float)
    outlier_mask = np.zeros(len(x), dtype=bool)
    mask = np.zeros(len(x), dtype=bool)
    cleaned = x
    if hampel_enabled:
        cleaned, mask = hampel_filter(x, window=_odd(max(3, hampel_window_s * fs)), n_sigma=hampel_sigma)
        outlier_mask = mask & np.isfinite(x)
    smoothed = smooth_signal(
        cleaned,
        fs=fs,
        method=str(params.get(f"{prefix}_smoother", "savgol")),
        window_s=float(params.get(f"{prefix}_window_s", 2.0)),
        polyorder=int(params.get(f"{prefix}_polyorder", 3)),
        cutoff_hz=float(params.get(f"{prefix}_cutoff_hz", 1.0)),
        order=int(params.get(f"{prefix}_order", 2)),
        whittaker_lambda=float(params.get(f"{prefix}_lambda", 1e5)),
    )

    resid = cleaned - smoothed
    rv = resid[np.isfinite(resid)]
    return {
        "cleaned": cleaned,
        "smoothed": smoothed,
        "outlier_mask": outlier_mask,
        "raw_roughness": roughness(x),
        "smooth_roughness": roughness(smoothed),
        "residual_std": float(np.std(rv)) if len(rv) > 2 else 0.0,
        "n_outliers": int(outlier_mask.sum()),
    }
