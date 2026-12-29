from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import savgol_filter

from .models import Gauge, StrainFile


def detect_onset(t: np.ndarray, y: np.ndarray, direction: Optional[int] = None) -> Dict[str, Any]:


    t = np.asarray(t, dtype=float)
    y = np.asarray(y, dtype=float)
    n = len(y)
    info: Dict[str, Any] = {"onset_idx": 0, "onset_s": float(t[0]) if n else 0.0, "baseline": 0.0, "detected": False}
    if n < 20:
        return info
    base_k = int(min(20, max(5, n // 20)))
    base = y[:base_k]
    e0 = float(np.nanmedian(base))
    mad = float(np.nanmedian(np.abs(base - e0)))
    sigma = 1.4826 * mad
    if direction is None or direction == 0:

        k = max(5, n // 3)
        direction = 1 if (np.nanmedian(y[-k:]) - np.nanmedian(y[:k])) > 0 else -1
    direction = 1 if direction > 0 else -1
    sm = median_filter(np.nan_to_num(y, nan=e0), size=5, mode="nearest")
    dev = direction * (sm - e0)
    rng = float(np.nanmax(dev)) if n else 0.0
    thr = max(0.03, 6.0 * sigma)
    if rng > 0:
        thr = min(thr, 0.25 * rng)
    run = int(min(15, max(5, n // 10)))
    found = None
    for i in range(0, max(0, n - run)):
        seg = dev[i:i + run]
        if np.all(seg > thr):
            found = i
            break
    info.update({"baseline": e0, "baseline_sigma": sigma, "threshold_pct": thr, "run_samples": run, "direction": int(direction)})
    if found is not None:
        info.update({"onset_idx": int(found), "onset_s": float(t[found]), "detected": True})
    return info


def detect_strain_jump(
    t: np.ndarray,
    y: np.ndarray,
    onset_s: Optional[float],
    direction: Optional[int] = None,
) -> Dict[str, Any]:


    t_arr = np.asarray(t, dtype=float)
    y_arr = np.asarray(y, dtype=float)
    info: Dict[str, Any] = {
        "detected": False,
        "jump_s": None,
        "jump_rate_pct_per_s": None,
        "threshold_pct_per_s": None,
        "noise_pct_per_s": None,
        "window_samples": None,
        "run_samples": None,
        "fs_hz": None,
    }
    valid = np.isfinite(t_arr) & np.isfinite(y_arr)
    t_arr = t_arr[valid]
    y_arr = y_arr[valid]
    n = len(t_arr)
    if n < 20:
        return info
    dt = np.diff(t_arr)
    dt = dt[dt > 0]
    fs = float(1.0 / np.median(dt)) if len(dt) else 10.0
    fs = float(max(1.0, min(fs, 500.0)))

    win = max(5, int(round(fs * 1.0)))
    if win % 2 == 0:
        win += 1
    max_win = n if n % 2 == 1 else n - 1
    win = min(win, max_win)
    if win < 5:
        return info
    try:
        sm = savgol_filter(y_arr, window_length=win, polyorder=2)
    except Exception:
        return info
    d = np.gradient(sm, t_arr)
    sign = 1 if (direction is None or direction == 0 or direction > 0) else -1
    d_dir = d * sign
    onset_val = float(onset_s) if (onset_s is not None and np.isfinite(onset_s)) else None
    pre_end = (onset_val - 3.0) if onset_val is not None else float(t_arr[0] + 5.0)
    pre_end = max(float(t_arr[0]) + 2.0, pre_end)
    pre = t_arr < pre_end
    if int(pre.sum()) < 10:
        pre = np.zeros(n, dtype=bool)
        pre[: max(10, n // 5)] = True
    pre_d = d_dir[pre]
    noise = float(1.4826 * np.median(np.abs(pre_d - np.median(pre_d)))) if len(pre_d) else 0.0
    threshold = float(max(4.0 * noise, 0.010))
    search_start = (onset_val - 2.0) if onset_val is not None else float(t_arr[0])
    start_idx = int(np.searchsorted(t_arr, search_start, side="left"))
    run = int(max(3, min(10, int(round(fs * 0.4)))))
    found = None
    for i in range(max(0, start_idx), max(0, n - run) + 1):
        if np.all(d_dir[i:i + run] > threshold):
            found = i
            break
    info.update({
        "threshold_pct_per_s": threshold,
        "noise_pct_per_s": noise,
        "window_samples": int(win),
        "run_samples": run,
        "fs_hz": fs,
    })
    if found is not None:
        info.update({
            "detected": True,
            "jump_s": float(t_arr[found]),
            "jump_rate_pct_per_s": float(d_dir[found]),
        })
    return info


def detect_break(t: np.ndarray, y: np.ndarray) -> Dict[str, Any]:

    t = np.asarray(t, dtype=float)
    y = np.asarray(y, dtype=float)
    n = len(y)
    info: Dict[str, Any] = {
        "break_idx": int(max(0, n - 1)),
        "break_s": float(t[-1]) if n else 0.0,
        "detected": False,
        "jump_pct": 0.0,
        "reason": "",
    }
    if n < 10:
        return info
    finite = np.isfinite(y)
    yf = np.where(finite, y, np.nanmedian(y[finite]) if finite.any() else 0.0)
    sm = median_filter(yf, size=3, mode="nearest")
    d = np.diff(sm)
    dt = np.diff(t)
    med_dt = float(np.median(dt[dt > 0])) if np.any(dt > 0) else 0.1
    step_ok = dt <= max(2.0, 10.0 * med_dt)
    med_d = float(np.median(d[step_ok])) if step_ok.any() else 0.0
    mad_d = float(np.median(np.abs(d[step_ok] - med_d))) if step_ok.any() else 0.0
    sigma_d = 1.4826 * mad_d
    thr = max(0.35, 12.0 * sigma_d)
    moved = np.abs(sm - sm[0]) > 0.5
    jump_idx = None
    for i in range(n - 1):
        if not step_ok[i] or not moved[i]:
            continue
        if abs(d[i]) > thr:
            jump_idx = int(i)
            info["jump_pct"] = float(abs(d[i]))
            break
    sat = np.where(np.abs(sm) > 60.0)[0]
    sat_idx = int(sat[0]) if len(sat) else None
    candidates = [x for x in (jump_idx, sat_idx) if x is not None]
    if candidates:
        bi = int(min(candidates))
        info.update({
            "break_idx": bi,
            "break_s": float(t[bi]),
            "detected": True,
            "reason": "saturation" if bi == sat_idx and bi != jump_idx else "jump",
            "dt_step": med_dt,
            "threshold_pct": thr,
            "noise_sigma_pct": sigma_d,
        })
    return info


def _interp_with_nan(t_src: np.ndarray, v_src: np.ndarray, t_ref: np.ndarray) -> np.ndarray:
    out = np.interp(t_ref, t_src, v_src, left=np.nan, right=np.nan)
    eps = 1e-9 * max(1.0, float(np.nanmax(np.abs(t_ref))) if len(t_ref) else 1.0)
    out[(t_ref < t_src[0] - eps) | (t_ref > t_src[-1] + eps)] = np.nan
    return out


def _nanfuse(arrs: List[np.ndarray], method: str = "median") -> np.ndarray:
    if not arrs:
        return np.array([], dtype=float)
    stack = np.vstack(arrs)
    import warnings as _warnings

    with _warnings.catch_warnings():
        _warnings.simplefilter("ignore", category=RuntimeWarning)
        with np.errstate(invalid="ignore"):
            if method == "mean":
                return np.nanmean(stack, axis=0)
            return np.nanmedian(stack, axis=0)


def prepare_strain(
    strain_file: StrainFile,
    stress_duration_s: float,
    params: Dict[str, Any],
    stress_start_s: Optional[float] = None,
) -> Dict[str, Any]:


    logs: List[str] = list(strain_file.log)
    gauges = strain_file.gauges
    if not gauges:
        raise ValueError(f"应变文件 {strain_file.sample_id} 中没有标距数据")
    T = float(stress_duration_s)
    if T <= 0:
        raise ValueError("应力信号时长无效")

    complete = [g for g in gauges if g.complete]
    if not complete:
        logs.append(f"[WARN] 样品 {strain_file.sample_id}: 所有标距工作表均不完整，将仅使用已有片段")
        complete = list(gauges)


    gauge_info: List[Dict[str, Any]] = []
    work: List[Dict[str, Any]] = []
    for g in gauges:
        t = np.asarray(g.t, dtype=float)
        y_raw = np.asarray(g.strain_pct, dtype=float)
        finite = np.isfinite(t) & np.isfinite(y_raw)
        t = t[finite]
        y_raw = y_raw[finite]
        base = float(np.median(y_raw[: min(20, len(y_raw))])) if len(y_raw) else 0.0
        y = y_raw - base if params.get("zero_baseline", True) else y_raw.copy()
        br = detect_break(t, y) if g.complete else {
            "break_idx": int(len(t) - 1), "break_s": float(t[-1]) if len(t) else 0.0,
            "detected": False, "reason": "incomplete",
        }
        if g.complete and not br["detected"]:
            logs.append(
                f"[WARN] {g.name}: 未检测到明显的跟踪失稳点，使用记录末端 {t[-1]:.1f} s 作为终点"
            )
        bi = int(br["break_idx"])

        end_idx = max(0, min(bi, len(t) - 1))
        rec = {
            "gauge": g,
            "t": t,
            "strain_raw": y_raw,
            "strain": y,
            "baseline": base,
            "end_idx": end_idx,
            "break_s": float(t[end_idx]) if len(t) else 0.0,
            "break_detected": bool(br["detected"]),
            "break_reason": br.get("reason", ""),
            "complete": bool(g.complete),
        }
        work.append(rec)
        gauge_info.append({
            "name": g.name,
            "n_rows": int(len(t)),
            "duration_s": float(t[-1]) if len(t) else 0.0,
            "sample_dt_s": float(g.sample_dt_s),
            "baseline_pct": base,
            "break_s": rec["break_s"],
            "break_detected": rec["break_detected"],
            "break_reason": rec["break_reason"],
            "complete": bool(g.complete),
            "reason": g.reason,
            "included_in_fusion": bool(g.complete),
            "wall_start": g.wall_start,
            "wall_end": g.wall_end,
            "time_col": g.time_col,
            "strain_col": g.strain_col,
            "file_last_pct": float(y_raw[-1]) if len(y_raw) else None,
            "used_last_pct": float(y_raw[end_idx]) if len(y_raw) else None,
        })
        if g.complete and br["detected"] and len(y_raw):
            logs.append(
                f"[INFO] {g.name}: 取值列 {g.strain_col or '应变值（%）列'}；失稳截断于 "
                f"{t[end_idx]:.1f} s（G列值 {float(y_raw[end_idx]):.3f}%），文件末值 {float(y_raw[-1]):.3f}% 不采用"
            )

    complete_work = [w for w in work if w["complete"]]
    if not complete_work:
        complete_work = work

    direction = None
    dir_votes = []
    for w in complete_work:
        if w["break_detected"] and len(w["strain"]) > 10:
            seg = w["strain"][max(0, w["end_idx"] - 30): w["end_idx"] + 1]
            if len(seg):
                dir_votes.append(float(np.median(seg) - w["baseline"]))
    if dir_votes:
        direction = 1 if float(np.median(dir_votes)) > 0 else -1


    ref = max(complete_work, key=lambda w: w["t"][-1] if len(w["t"]) else 0.0)
    t_ref = ref["t"]
    stacked = []
    for w in complete_work:
        if len(w["t"]) == 0:
            continue
        stacked.append(_interp_with_nan(w["t"], w["strain"], t_ref))
    fused_native = _nanfuse(stacked, str(params.get("fusion", "median")))
    valid_native = np.isfinite(fused_native)
    if valid_native.sum() < 20:
        raise ValueError("多标距应变信号有效点不足，无法检测起载点")
    on = detect_onset(t_ref, fused_native, direction=direction)
    onset_idx = int(on["onset_idx"])
    on_s = float(on["onset_s"])
    auto_on_s = on_s
    if not on["detected"]:
        logs.append(f"[WARN] 未检测到明显的起载点，使用记录起点作为起载点")

    jump = detect_strain_jump(t_ref, fused_native, auto_on_s, direction=direction)
    if jump["detected"]:
        logs.append(
            f"[INFO] 应变导数辅助起点: {jump['jump_s']:.2f} s（dε/dt={jump['jump_rate_pct_per_s']:.4f} %/s，"
            f"阈值 {jump['threshold_pct_per_s']:.4f} %/s）"
        )
    else:
        logs.append("[INFO] 未检测到明显的应变导数突变点（仅影响辅助起点标记）")

    br_times = [w["break_s"] for w in complete_work if w["break_detected"]]
    if br_times:
        br_s = float(np.median(br_times))
    else:
        br_s = float(min(w["break_s"] for w in complete_work))
        logs.append("[WARN] 使用各标距终点作为样品失稳点（未检测到明显跳变）")

    onset_override_s: Optional[float] = None
    raw_onset_override = params.get("strain_start_override_s")
    if raw_onset_override not in (None, "", "null", "None"):
        try:
            ov = float(raw_onset_override)
            if np.isfinite(ov) and ov >= float(t_ref[0]) and ov < br_s:
                onset_override_s = ov
                on_s = ov
                onset_idx = int(np.searchsorted(t_ref, ov, side="left"))
                logs.append(
                    f"[INFO] 应变起点采用手动覆盖: {ov:.2f} s（自动检测 {auto_on_s:.2f} s）"
                )
            else:
                logs.append(
                    f"[WARN] 应变起点覆盖 {raw_onset_override} s 超出有效范围（{float(t_ref[0]):.1f}–{br_s:.1f} s），已使用自动检测值 {auto_on_s:.2f} s"
                )
        except (TypeError, ValueError):
            logs.append("[WARN] 应变起点覆盖值无效，已使用自动检测值")
    if br_s - on_s < max(5.0, 0.02 * T):
        logs.append(
            f"[WARN] 检测到的加载区间过短（{on_s:.1f} → {br_s:.1f} s），改用记录段端点进行对齐"
        )
        on_s = float(t_ref[0])
        br_s = float(t_ref[-1])
        onset_override_s = None


    mode = str(params.get("align_mode", "auto")).lower()
    offset = float(params.get("time_offset_s", 0.0) or 0.0)
    stress_start = None
    if stress_start_s is not None:
        try:
            v = float(stress_start_s)
            if np.isfinite(v):
                stress_start = v
        except (TypeError, ValueError):
            stress_start = None
    if mode == "auto":
        s = T / (br_s - on_s) if br_s > on_s else 1.0
        mapped = lambda t: (np.asarray(t, dtype=float) - on_s) * s + offset
        scale = s
    elif mode == "load":


        s0 = stress_start if stress_start is not None else 0.0
        if not np.isfinite(s0) or s0 <= 0.0 or s0 >= T - 1e-6:
            s0 = 0.0
        scale = (T - s0) / (br_s - on_s) if br_s > on_s and T > s0 else 1.0
        mapped = lambda t, s0=s0, scale=scale: s0 + (np.asarray(t, dtype=float) - on_s) * scale + offset
    elif mode == "end":
        mapped = lambda t: np.asarray(t, dtype=float) - br_s + T + offset
        scale = 1.0
    elif mode == "onset":
        mapped = lambda t: np.asarray(t, dtype=float) - on_s + offset
        scale = 1.0
    elif mode == "manual":
        mapped = lambda t: np.asarray(t, dtype=float) + offset
        scale = 1.0
    else:
        raise ValueError(f"未知对齐模式: {mode}")

    t_grid = np.linspace(0.0, T, int(round(T * 10.0)) + 1)

    mapped_gauges = []
    for w in work:
        t = w["t"]
        end_idx = w["end_idx"]
        t_seg = t[: end_idx + 1]
        y_seg = w["strain"][: end_idx + 1]
        if len(t_seg) < 2:
            mapped_gauges.append({"name": w["gauge"].name, "t": mapped(t_seg), "strain": y_seg, "complete": w["complete"]})
            continue
        mapped_gauges.append({
            "name": w["gauge"].name,
            "t": mapped(t_seg),
            "strain": y_seg,
            "complete": w["complete"],
        })


    for mg, gi in zip(mapped_gauges, gauge_info):
        gi["mapped_start_s"] = float(mg["t"][0])
        gi["mapped_end_s"] = float(mg["t"][-1])

    mapped_onset_s = float(mapped(np.array([on_s]))[0])
    mapped_break_s = float(mapped(np.array([br_s]))[0])
    mapped_jump_s = None
    if jump["detected"] and jump["jump_s"] is not None:
        mapped_jump_s = float(mapped(np.array([float(jump["jump_s"])]))[0])
    start_mismatch_s = None
    start_adjust_s = None
    if stress_start is not None:
        start_mismatch_s = mapped_onset_s - stress_start
        start_adjust_s = stress_start - mapped_onset_s
    anchors = {
        "mode": mode,
        "onset_s": on_s,
        "break_s": br_s,
        "stress_duration_s": T,
        "scale": float(scale),
        "stretch_ratio": float(T / (br_s - on_s)) if br_s > on_s else 1.0,
        "time_offset_s": offset,
        "onset_detected": bool(on["detected"]) or (onset_override_s is not None),
        "onset_auto_s": float(auto_on_s),
        "onset_overridden": bool(onset_override_s is not None),
        "break_detected": bool(br_times),
        "onset_baseline_pct": float(on.get("baseline", 0.0)),
        "onset_threshold_pct": float(on.get("threshold_pct", 0.0)),
        "stress_start_s": stress_start,
        "strain_jump_s": jump["jump_s"],
        "strain_jump_rate_pct_per_s": jump["jump_rate_pct_per_s"],
        "strain_jump_threshold_pct_per_s": jump["threshold_pct_per_s"],
        "strain_jump_detected": bool(jump["detected"]),
        "mapped_strain_jump_s": mapped_jump_s,
        "mapped_onset_s": mapped_onset_s,
        "mapped_break_s": mapped_break_s,
        "start_mismatch_s": start_mismatch_s,
        "start_adjust_s": start_adjust_s,
    }
    if mode == "auto":
        logs.append(
            f"[INFO] 自动对齐: 起载点 {on_s:.1f} s → 0 s；失稳点 {br_s:.1f} s → {T:.1f} s；时间伸缩系数 {scale:.4f}"
            + (f"；附加偏移 {offset:+.1f} s" if offset else "")
        )
    elif mode == "load":
        s0_text = f"{stress_start:.2f}" if stress_start is not None else "未检测到(按0)"
        logs.append(
            f"[INFO] 载荷起点对齐: 应力载荷起点 {s0_text} s；应变起载点 {on_s:.1f} s → {mapped_onset_s:.2f} s；"
            f"失稳点 {br_s:.1f} s → {mapped_break_s:.1f} s；时间伸缩系数 {scale:.4f}"
            + (f"；附加偏移 {offset:+.1f} s" if offset else "")
        )
    else:
        logs.append(f"[INFO] 对齐模式 {mode}: 应变时间映射 τ = f(t)（伸缩系数 {scale:.4f}，附加偏移 {offset:+.1f} s）")

    return {
        "anchors": anchors,
        "gauges": gauge_info,
        "mapped_gauges": mapped_gauges,
        "logs": logs,
        "n_complete": sum(1 for g in gauges if g.complete),
    }
