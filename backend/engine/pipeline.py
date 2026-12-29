from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..config import DEFAULT_GROUPS, GROUP_COLORS, merge_params
from . import parsers
from .errors import ProcessingError
from .filters import _odd, hampel_filter, lowfreq_wiggle_rms, roughness, smooth_signal, smooth_series
from .fitting import fit_ramberg_osgood
from .metrics import curve_metrics, detect_stress_start, shift_yield_curve, summarize_group
from .models import Gauge, StrainFile, StressFile, StressSection
from .strain import _interp_with_nan, _nanfuse, prepare_strain


_STRESS_CACHE: Dict[Tuple[str, int, int, Optional[float]], StressFile] = {}
_STRAIN_CACHE: Dict[Tuple[str, int, int], StrainFile] = {}


def clear_cache() -> None:
    _STRESS_CACHE.clear()
    _STRAIN_CACHE.clear()


def _mtime_key(path: Path) -> Tuple[str, int, int]:
    st = path.stat()
    return (str(path), int(st.st_mtime_ns), int(st.st_size))


def parse_stress_cached(
    path: Path,
    area_override: Optional[float],
    area_overrides: Optional[Dict[str, float]] = None,
) -> StressFile:
    area_key = tuple(sorted((str(k), float(v)) for k, v in (area_overrides or {}).items()))
    key = _mtime_key(path) + (area_override, area_key)
    if key not in _STRESS_CACHE:
        _STRESS_CACHE[key] = parsers.parse_stress_file(
            str(path), area_override=area_override, area_overrides=area_overrides
        )
    return _STRESS_CACHE[key]


def parse_strain_cached(path: Path) -> StrainFile:
    key = _mtime_key(path)
    if key not in _STRAIN_CACHE:
        _STRAIN_CACHE[key] = parsers.parse_strain_file(str(path))
    return _STRAIN_CACHE[key]


_STRESS_EXTS = {".csv", ".xlsx", ".xlsm", ".xls", ".txt"}
_STRAIN_EXTS = {".xlsx", ".xlsm", ".xls", ".csv", ".txt"}


def _is_temp_file(p: Path) -> bool:
    return p.name.startswith("~$") or p.name.startswith(".")


def discover_files(root: Path) -> Dict[str, Any]:

    root = Path(root)
    if not root.exists():
        raise ProcessingError(f"数据目录不存在: {root}")
    files = [p for p in root.rglob("*") if p.is_file() and not _is_temp_file(p)]
    stress_files: List[Path] = []
    strain_files: List[Path] = []
    for p in files:
        if p.suffix.lower() not in (_STRESS_EXTS | _STRAIN_EXTS):
            continue
        parts = [x.lower() for x in p.parts]
        joined = "/".join(parts)
        is_stress_dir = ("应力数据" in joined) or ("/stress" in joined) or ("stress_data" in joined)
        is_strain_dir = ("应变数据" in joined) or ("/strain" in joined) or ("strain_data" in joined)
        if is_stress_dir and not is_strain_dir:
            if p.suffix.lower() in _STRESS_EXTS:
                stress_files.append(p)
            continue
        if is_strain_dir and not is_stress_dir:
            if p.suffix.lower() in _STRAIN_EXTS:
                strain_files.append(p)
            continue

        name = p.stem
        if "应力" in name or "stress" in name.lower():
            if p.suffix.lower() in _STRESS_EXTS:
                stress_files.append(p)
        elif p.suffix.lower() in (".xlsx", ".xlsm", ".xls") and re.fullmatch(r"[A-Za-z0-9_\-\s]+", name):
            strain_files.append(p)
        elif p.suffix.lower() == ".csv":
            stress_files.append(p)

    if not strain_files:
        for p in files:
            if p in stress_files or p.suffix.lower() not in (".xlsx", ".xlsm"):
                continue
            try:
                import openpyxl

                wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
                ws = wb.worksheets[0]
                first = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
                wb.close()
                txt = " ".join(str(c) for c in first if c is not None)
                if "应变" in txt or "strain" in txt.lower():
                    strain_files.append(p)
            except Exception:
                continue
    if not stress_files:

        for p in files:
            if p not in strain_files:
                continue
            if p.suffix.lower() in (".csv", ".txt"):
                txt = parsers.read_text_auto(str(p))[:20000]
                if ("载荷" in txt or "应力" in txt) and "时间" in txt and "应变" not in txt.split("\n")[0]:
                    strain_files.remove(p)
                    stress_files.append(p)
    strain_files.sort(key=lambda p: _natural_key(p.stem))
    stress_files.sort(key=lambda p: p.name)
    return {"root": str(root), "stress_files": stress_files, "strain_files": strain_files}


def _natural_key(text: str) -> List[Any]:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(text))]


def _group_for(sample_id: str, group_map: Dict[str, List[str]]) -> str:
    for gname, members in group_map.items():
        if sample_id in [parsers.norm_id(m) for m in members]:
            return gname
    return "未分组"


def _round_list(arr: np.ndarray, ndigits: int = 6, scale: float = 1.0) -> List[Optional[float]]:
    a = np.asarray(arr, dtype=float) * scale
    out: List[Optional[float]] = []
    for v in a:
        if np.isfinite(v):
            out.append(round(float(v), ndigits))
        else:
            out.append(None)
    return out


def analyze_sample(
    stress: StressSection,
    strain_file: StrainFile,
    params: Dict[str, Any],
    group: str,
) -> Dict[str, Any]:
    logs: List[str] = []
    messages: List[str] = []
    sample_id = strain_file.sample_id
    logs.extend(f"[应力] {m}" for m in stress.log)
    if stress.stress_mpa is None or len(stress.stress_mpa) < 10:
        raise ProcessingError(f"样品 {sample_id}: 应力信号缺失或不足（请检查截面积/载荷列）")
    t = np.asarray(stress.t, dtype=float)
    T = float(t[-1])
    if T <= 0:
        raise ProcessingError(f"样品 {sample_id}: 应力时间为零")
    dt = np.diff(t)
    fs = float(1.0 / np.median(dt[dt > 0])) if np.any(dt > 0) else 10.0
    fs = float(np.clip(fs, 1.0, 200.0))
    if len(t) > 1:
        t = np.linspace(0.0, T, len(t))
        dt = np.diff(t)
        fs = 1.0 / np.median(dt[dt > 0]) if (dt > 0).any() else fs
    stress_raw = np.asarray(stress.stress_mpa, dtype=float)
    params_eff = dict(params)


    hw = _odd(max(3, float(params_eff.get("hampel_window_s", 1.0)) * fs))
    hs = float(params_eff.get("hampel_sigma", 3.0))
    hampel_on = bool(params_eff.get("hampel_enabled", True))
    st = smooth_series(
        stress_raw, fs, params_eff, prefix="stress",
        hampel_window_s=float(params_eff.get("hampel_window_s", 1.0)),
        hampel_sigma=hs, hampel_enabled=hampel_on,
    )
    stress_clean = st["cleaned"]
    stress_smooth = st["smoothed"]


    load_start = detect_stress_start(t, stress_clean, fs)
    if load_start.get("detected"):
        logs.append(
            f"[INFO] 应力载荷起点检测: {load_start['start_s']:.2f} s（预加载基线 {load_start['baseline_mpa']:.2f} MPa，"
            f"阈值 {load_start['threshold_mpa']:.2f} MPa）"
        )
    else:
        logs.append("[WARN] 未检测到明显的载荷上升起点；载荷起点暂按 0 s 处理，可修改“对齐模式/附加时间偏移”手动对齐")
    auto_stress_start = float(load_start["start_s"]) if load_start.get("detected") else None
    stress_start_override = None
    raw_stress_override = params_eff.get("stress_start_override_s")
    if raw_stress_override not in (None, "", "null", "None"):
        try:
            ov = float(raw_stress_override)
            if np.isfinite(ov) and 0.0 <= ov < T:
                stress_start_override = ov
                auto_text = f"{auto_stress_start:.2f}" if auto_stress_start is not None else "未检测"
                logs.append(f"[INFO] 应力载荷起点采用手动覆盖: {ov:.2f} s（自动检测 {auto_text} s）")
            else:
                logs.append(f"[WARN] 应力载荷起点覆盖 {raw_stress_override} s 超出有效范围（0–{T:.1f} s），已忽略")
        except (TypeError, ValueError):
            logs.append("[WARN] 应力载荷起点覆盖值无效，已忽略")
    effective_stress_start = stress_start_override if stress_start_override is not None else auto_stress_start


    prep = prepare_strain(
        strain_file, T, params_eff,
        stress_start_s=effective_stress_start,
    )
    prep["anchors"].update({
        "stress_start_detected": bool(load_start.get("detected")) or (stress_start_override is not None),
        "stress_start_auto_s": auto_stress_start,
        "stress_start_overridden": bool(stress_start_override is not None),
        "stress_start_baseline_mpa": load_start.get("baseline_mpa"),
        "stress_start_threshold_mpa": load_start.get("threshold_mpa"),
    })
    logs.extend(prep["logs"])
    ginfo = prep["gauges"]
    mapped = prep["mapped_gauges"]

    grid = t
    raw_arrays: List[np.ndarray] = []
    for mg, gi in zip(mapped, ginfo):
        ty = np.asarray(mg["t"], dtype=float)
        yy = np.asarray(mg["strain"], dtype=float)
        if len(ty) >= 2:
            g = np.interp(grid, ty, yy, left=np.nan, right=np.nan)
            tol = 1e-9 * max(1.0, T)
            g[(grid < ty[0] - tol) | (grid > ty[-1] + tol)] = np.nan

        else:
            g = np.full(len(grid), np.nan)
        raw_arrays.append(g)

    complete_idx = [i for i, gi in enumerate(ginfo) if gi["complete"]]
    if not complete_idx:
        complete_idx = list(range(len(ginfo)))
        logs.append("[WARN] 没有完整标距，融合将使用全部可用片段")
    fusion = str(params_eff.get("fusion", "median")).lower()

    fused_raw = _nanfuse([raw_arrays[i] for i in complete_idx], fusion)

    cleaned_arrays: List[np.ndarray] = []
    n_outliers_gauge: List[int] = []
    for i, arr in enumerate(raw_arrays):
        if hampel_on:
            cl, mask = hampel_filter(arr, window=hw, n_sigma=hs)
        else:
            cl, mask = arr.copy(), np.zeros(len(arr), dtype=bool)
        cleaned_arrays.append(cl)
        n_outliers_gauge.append(int(np.nansum(mask)) if np.isfinite(mask).any() else 0)
        ginfo[i]["n_outliers"] = n_outliers_gauge[-1]
    if hampel_on:
        total_out = sum(n_outliers_gauge[i] for i in complete_idx)
        logs.append(f"[INFO] Hampel 去毛刺（窗口 {hw} 点 / {float(params_eff.get('hampel_window_s', 1.0)):g} s，{hs:g}σ）: 应变通道共替换 {total_out} 个异常点")

    fused_clean = _nanfuse([cleaned_arrays[i] for i in complete_idx], fusion)

    strain_smooth_kwargs = dict(
        method=str(params_eff.get("strain_smoother", "savgol")),
        window_s=float(params_eff.get("strain_window_s", 2.0)),
        polyorder=int(params_eff.get("strain_polyorder", 3)),
        cutoff_hz=float(params_eff.get("strain_cutoff_hz", 1.0)),
        order=int(params_eff.get("strain_order", 2)),
        whittaker_lambda=float(params_eff.get("strain_lambda", 1e5)),
    )
    fused_smooth = smooth_signal(fused_clean, fs, **strain_smooth_kwargs)
    gauge_smooth_arrays: List[np.ndarray] = []
    for i, cl in enumerate(cleaned_arrays):
        if np.isfinite(cl).sum() >= 5:
            gauge_smooth_arrays.append(smooth_signal(cl, fs, **strain_smooth_kwargs))
        else:
            gauge_smooth_arrays.append(cl.copy())


    adaptive_info: Dict[str, Any] = {"enabled": False, "method": "whittaker", "lambda": None}
    if bool(params_eff.get("adaptive_enhance", True)):
        try:
            target = float(params_eff.get("adaptive_enhance_target_pct", 0.0022))
            max_lam = float(params_eff.get("adaptive_enhance_max_lambda", 3e6))
            ladder = [1e5, 2e5, 3.5e5, 5e5, 7.5e5, 1e6, 1.5e6, 2e6, 3e6, 5e6, 8e6, 1.2e7, 2e7]
            cands = [l for l in ladder if l <= max_lam * (1.0 + 1e-9)]
            if not cands or cands[-1] < max_lam * 0.999:
                cands.append(max_lam)
            base_curve = fused_smooth
            w_before = lowfreq_wiggle_rms(base_curve, fs)
            chosen_lam = None
            w_after = w_before
            best_curve = None
            if np.isfinite(w_before) and w_before > target:
                for lam in cands:
                    cand_curve = smooth_signal(base_curve, fs, method="whittaker", whittaker_lambda=lam)
                    w_cand = lowfreq_wiggle_rms(cand_curve, fs)
                    if w_cand <= target or lam == cands[-1]:
                        chosen_lam, w_after, best_curve = float(lam), float(w_cand), cand_curve
                        break
            if chosen_lam is not None and best_curve is not None:
                fused_smooth = best_curve
                for gi in range(len(gauge_smooth_arrays)):
                    gauge_smooth_arrays[gi] = smooth_signal(
                        gauge_smooth_arrays[gi], fs, method="whittaker", whittaker_lambda=chosen_lam
                    )
                logs.append(
                    f"[INFO] 全程自适应强化平滑: 基础曲线 0.05–0.8 Hz 起伏 {w_before:.4f}% → 目标 ≤{target:.4f}%，"
                    f"自动选取 Whittaker λ={chosen_lam:.2e}（残余 {w_after:.4f}%），已同步到各虚拟引伸计"
                )
                adaptive_info = {
                    "enabled": True, "method": "whittaker", "lambda": chosen_lam,
                    "target_pct": target, "max_lambda": max_lam,
                    "wiggle_before_pct": float(w_before), "wiggle_after_pct": float(w_after),
                    "evaluated": int(cands.index(chosen_lam) + 1) if chosen_lam in cands else None,
                }
            else:
                adaptive_info = {
                    "enabled": True, "method": "whittaker", "lambda": None,
                    "target_pct": target, "max_lambda": max_lam,
                    "wiggle_before_pct": float(w_before), "wiggle_after_pct": float(w_before),
                    "evaluated": 0,
                }
                logs.append(
                    f"[INFO] 全程自适应强化平滑: 基础曲线 0.05–0.8 Hz 起伏 {w_before:.4f}% 已不高于目标 {target:.4f}%，无需叠加"
                )
        except Exception as exc:
            adaptive_info = {"enabled": False, "method": "whittaker", "lambda": None, "error": str(exc)}
            logs.append(f"[WARN] 全程自适应强化平滑失败，已跳过: {exc}")


    if bool(params_eff.get("elastic_enhance", True)):
        try:
            prelim = curve_metrics(grid, stress_smooth, -fused_smooth, params_eff)
            zone_e = prelim.get("Rp02_strain_pct")
            if zone_e is None:
                ef = prelim.get("elastic_fit") or {}
                zone_e = (ef.get("e_max_pct") or 0.0) * 2.0 if ef else None
            t_end = None
            if zone_e is not None and np.isfinite(zone_e) and zone_e > 0:
                idx = np.where((-fused_smooth) >= float(zone_e))[0]
                if len(idx) and int(idx[0]) > 0:
                    t_end = float(grid[int(idx[0])])
            if t_end is not None and t_end > 0:
                cutoff = float(params_eff.get("elastic_enhance_cutoff_hz", 0.08))
                order = int(params_eff.get("elastic_enhance_order", 4))
                blend = min(max(float(params_eff.get("elastic_enhance_blend", 0.15)), 0.02), 0.8)
                w = np.clip((t_end - grid) / max(t_end * blend, 1e-6), 0.0, 1.0)
                w = 0.5 - 0.5 * np.cos(np.pi * w)
                strong = smooth_signal(fused_clean, fs, method="butter", cutoff_hz=cutoff, order=order)
                base_smooth = fused_smooth
                mixed = w * strong + (1.0 - w) * base_smooth
                fused_smooth = np.where((w > 0) & np.isfinite(strong), mixed, base_smooth)
                for gi in range(len(gauge_smooth_arrays)):
                    cl = cleaned_arrays[gi]
                    if np.isfinite(cl).sum() >= 5:
                        stg = smooth_signal(cl, fs, method="butter", cutoff_hz=cutoff, order=order)
                        mixed_g = w * stg + (1.0 - w) * gauge_smooth_arrays[gi]
                        gauge_smooth_arrays[gi] = np.where((w > 0) & np.isfinite(stg), mixed_g, gauge_smooth_arrays[gi])
                logs.append(
                    f"[INFO] 弹性段强化平滑: 对齐时间 0–{t_end:.1f} s（至 Rp0.2 应变 {float(zone_e):.2f}%）叠加 "
                    f"{cutoff:g} Hz / {order} 阶零相位 Butterworth，末端 {blend*100:.0f}% 区间余弦过渡"
                )
            else:
                logs.append("[INFO] 弹性段强化平滑: 未定位到弹性段终点，已跳过")
        except Exception as exc:
            logs.append(f"[WARN] 弹性段强化平滑失败，已跳过: {exc}")


    e_comp_raw = -fused_raw
    e_comp_smooth = -fused_smooth
    gauge_comp_raw = [-a for a in raw_arrays]
    gauge_comp_smooth = [-a for a in gauge_smooth_arrays]


    toe_shift_pct = 0.0
    if params_eff.get("toe_correction"):
        _, fit0 = shift_yield_curve(e_comp_smooth, stress_smooth, params_eff)
        if fit0 is not None and np.isfinite(fit0.get("zero_strain_pct", np.nan)):
            shift = float(fit0["zero_strain_pct"])
            if abs(shift) <= 5.0:
                toe_shift_pct = shift
                e_comp_smooth = e_comp_smooth - shift
                e_comp_raw = e_comp_raw - shift
                gauge_comp_raw = [a - shift for a in gauge_comp_raw]
                gauge_comp_smooth = [a - shift for a in gauge_comp_smooth]
                logs.append(f"[INFO] Toe 修正: 按弹性线截距平移应变轴 {shift:+.3f}%（使弹性段过原点）")
            else:
                logs.append(f"[WARN] Toe 修正偏移 {shift:+.2f}% 超出合理范围（±5%），已忽略")
        else:
            logs.append("[WARN] 无法确定弹性线截距，已跳过 Toe 修正")


    metrics = curve_metrics(
        grid, stress_smooth, e_comp_smooth, params_eff,
        raw_stress=stress_raw, raw_e_pct=e_comp_raw,
    )
    if "error" in metrics:
        raise ProcessingError(f"样品 {sample_id}: {metrics['error']}")
    fit = None
    if params_eff.get("fit_model", True):
        E_mpa = None
        if metrics.get("E_GPa"):
            E_mpa = float(metrics["E_GPa"]) * 1000.0
        try:
            fit = fit_ramberg_osgood(
                e_comp_smooth, stress_smooth, E_mpa=E_mpa,
                e_max_pct=metrics.get("peak_strain_pct"),
            )
        except Exception as exc:
            logs.append(f"[WARN] Ramberg-Osgood 拟合失败: {exc}")


    e_frac = e_comp_smooth / 100.0
    true_strain_pct = np.where((e_frac >= 0) & (e_frac < 0.99), -np.log(np.clip(1.0 - e_frac, 1e-9, None)) * 100.0, np.nan)
    true_stress = np.where((e_frac >= 0) & (e_frac < 0.99), stress_smooth * (1.0 - np.clip(e_frac, 0, 0.99)), np.nan)


    resid_strain = fused_clean - fused_smooth
    resid_strain_v = resid_strain[np.isfinite(resid_strain)]
    jitter = {
        "strain_raw_roughness_pct": roughness(fused_raw),
        "strain_smooth_roughness_pct": roughness(e_comp_smooth),
        "strain_residual_std_pct": float(np.std(resid_strain_v)) if len(resid_strain_v) > 2 else 0.0,
        "stress_raw_roughness_mpa": roughness(stress_raw),
        "stress_smooth_roughness_mpa": roughness(stress_smooth),
        "stress_residual_std_mpa": float(st["residual_std"]),
    }
    if jitter["strain_raw_roughness_pct"] > 0:
        jitter["strain_jitter_reduction_pct"] = float(
            (1.0 - jitter["strain_smooth_roughness_pct"] / jitter["strain_raw_roughness_pct"]) * 100.0
        )
    else:
        jitter["strain_jitter_reduction_pct"] = 0.0
    if jitter["stress_raw_roughness_mpa"] > 0:
        jitter["stress_jitter_reduction_pct"] = float(
            (1.0 - jitter["stress_smooth_roughness_mpa"] / jitter["stress_raw_roughness_mpa"]) * 100.0
        )
    else:
        jitter["stress_jitter_reduction_pct"] = 0.0
    jitter["strain_lowfreq_wiggle_raw_pct"] = lowfreq_wiggle_rms(fused_raw, fs)
    jitter["strain_lowfreq_wiggle_smooth_pct"] = lowfreq_wiggle_rms(fused_smooth, fs)
    if jitter["strain_lowfreq_wiggle_raw_pct"] > 0:
        jitter["strain_lowfreq_reduction_pct"] = float(
            (1.0 - jitter["strain_lowfreq_wiggle_smooth_pct"] / jitter["strain_lowfreq_wiggle_raw_pct"]) * 100.0
        )
    else:
        jitter["strain_lowfreq_reduction_pct"] = 0.0


    for g in ginfo:
        if not g["complete"]:
            messages.append(f"标距「{g['name']}」数据不完整：{g['reason']}")
        if not g["included_in_fusion"]:
            messages.append(f"标距「{g['name']}」未参与多标距融合")
    if not prep["anchors"]["break_detected"]:
        messages.append("未检测到明显的跟踪失稳跳变，失稳点取记录末端")
    stress_max_warn = [m for m in stress.log if "不一致" in m]
    messages.extend(stress_max_warn)
    if stress.area_mm2 is None:
        messages.append("缺少截面积，应力可能未换算")
    status = "warn" if messages else "ok"


    side = {
        "time_s": _round_list(grid, 4),
        "stress_raw_mpa": _round_list(stress_raw, 3),
        "stress_mpa": _round_list(stress_smooth, 3),
        "strain_comp_raw_pct": _round_list(e_comp_raw, 5),
        "strain_comp_pct": _round_list(e_comp_smooth, 5),
        "true_stress_mpa": _round_list(true_stress, 3),
        "true_strain_pct": _round_list(true_strain_pct, 5),
        "gauges": [
            {
                "name": ginfo[i]["name"],
                "complete": ginfo[i]["complete"],
                "included": ginfo[i]["included_in_fusion"],
                "strain_comp_raw_pct": _round_list(gauge_comp_raw[i], 5),
                "strain_comp_pct": _round_list(gauge_comp_smooth[i], 5),
            }
            for i in range(len(ginfo))
        ],
    }

    sample = {
        "id": sample_id,
        "group": group,
        "status": status,
        "messages": messages,
        "meta": {
            "area_mm2": stress.area_mm2,
            "stress_file": os.path.basename(stress.path),
            "strain_file": os.path.basename(strain_file.path),
            "force_max_kN": float(np.nanmax(stress.force_n) / 1000.0) if stress.force_n is not None else None,
            "stress_max_raw_mpa": float(np.nanmax(stress_raw)),
            "duration_s": T,
            "n_rows": int(len(grid)),
            "fs_hz": fs,
        },
        "stress": {
            "n": int(len(stress_raw)),
            "duration_s": T,
            "fs_hz": fs,
            "area_mm2": stress.area_mm2,
            "clock": stress.clock,
            "outliers": int(st["n_outliers"]),
            "max_raw_mpa": float(np.nanmax(stress_raw)),
            "load_start_s": effective_stress_start,
            "load_start_auto_s": auto_stress_start,
            "load_start_overridden": bool(stress_start_override is not None),
            "load_start_baseline_mpa": load_start.get("baseline_mpa"),
            "load_start_threshold_mpa": load_start.get("threshold_mpa"),
            "load_start_detected": bool(load_start.get("detected")) or (stress_start_override is not None),
        },
        "strain": {
            "gauges": ginfo,
            "anchors": prep["anchors"],
            "fusion": fusion,
            "n_complete": prep["n_complete"],
            "adaptive_enhance": adaptive_info,
            "toe_shift_pct": toe_shift_pct,
            "hampel_outliers": n_outliers_gauge,
            "jitter": jitter,
        },
        "metrics": metrics,
        "fit": fit,
        "curve": side,
        "log": logs,
    }
    return sample


def analyze_dataset(
    data_root: str | Path,
    param_overrides: Optional[Dict[str, Any]] = None,
    sample_ids: Optional[List[str]] = None,
    groups: Optional[Dict[str, List[str]]] = None,
) -> Dict[str, Any]:
    import time

    t0 = time.perf_counter()
    params = merge_params(param_overrides or {})
    group_map = groups or DEFAULT_GROUPS
    root = Path(data_root)
    disc = discover_files(root)
    stress_files: List[Path] = disc["stress_files"]
    strain_files: List[Path] = disc["strain_files"]
    dataset_log: List[str] = []
    if not stress_files:
        raise ProcessingError("未找到应力数据文件（应位于“应力数据”文件夹，或文件名包含“应力/stress”）")
    if not strain_files:
        raise ProcessingError("未找到应变数据文件（应位于“应变数据”文件夹，每个样品一个 Excel）")


    area_by_sample: Dict[str, float] = {}
    for sid, dim in (params.get("sample_dimensions") or {}).items():
        try:
            area_by_sample[str(sid)] = float(dim["length_mm"]) * float(dim["width_mm"])
        except (KeyError, TypeError, ValueError):
            continue
    sections: Dict[str, StressSection] = {}
    stress_file_logs: List[str] = []
    for p in stress_files:
        try:
            sf = parse_stress_cached(p, params.get("area_override_mm2"), area_by_sample)
        except Exception as exc:
            stress_file_logs.append(f"[ERROR] {p.name}: {exc}")
            continue
        for sid, sec in sf.sections.items():
            if sid in sections:
                stress_file_logs.append(f"[WARN] 样品 {sid} 在多个应力文件中出现，使用 {p.name} 中的版本")
            sections[sid] = sec
        stress_file_logs.extend(f"[{p.name}] {m}" for m in sf.log)
    if not sections:
        raise ProcessingError("应力文件中未解析出任何样品数据: " + "; ".join(stress_file_logs[:3]))


    strain_parsed: Dict[str, StrainFile] = {}
    strain_file_logs: List[str] = []
    for p in strain_files:
        try:
            sf = parse_strain_cached(p)
        except Exception as exc:
            strain_file_logs.append(f"[ERROR] {p.name}: {exc}")
            continue
        strain_parsed[sf.sample_id] = sf
    if not strain_parsed:
        raise ProcessingError("应变文件中未解析出任何样品数据: " + "; ".join(strain_file_logs[:3]))


    stress_ids = set(sections)
    strain_ids = set(strain_parsed)
    matched = strain_ids & stress_ids
    only_strain = sorted(strain_ids - stress_ids, key=_natural_key)
    only_stress = sorted(stress_ids - strain_ids, key=_natural_key)
    if only_strain:
        dataset_log.append(f"[WARN] 以下应变文件在应力文件中找不到同名样品，已跳过: {', '.join(only_strain)}")
    if only_stress:
        dataset_log.append(f"[INFO] 应力文件中另有 {len(only_stress)} 个未提供应变文件的样品: {', '.join(only_stress)}")
    if sample_ids:
        wanted = {parsers.norm_id(s) for s in sample_ids}
        matched = {s for s in matched if s in wanted}
    order = sorted(matched, key=_natural_key)
    if not order:
        raise ProcessingError("没有能够配对的应力/应变样品（请检查文件名与应力文件中的样品名是否一致）")

    results: List[Dict[str, Any]] = []
    all_overrides = params.get("modulus_overrides") or {}
    all_align_overrides = params.get("align_overrides") or {}
    for sid in order:
        group = _group_for(sid, group_map)
        override = all_overrides.get(sid) if isinstance(all_overrides, dict) else None
        align_override = all_align_overrides.get(sid) if isinstance(all_align_overrides, dict) else None
        sample_params = params
        if isinstance(override, dict):
            sample_params = dict(params)
            sample_params["modulus_mode"] = "manual"
            sample_params["modulus_strain_min_pct"] = float(override["min_pct"])
            sample_params["modulus_strain_max_pct"] = float(override["max_pct"])


            if "min_stress_mpa" in override and "max_stress_mpa" in override:
                sample_params["modulus_stress_min_mpa"] = float(override["min_stress_mpa"])
                sample_params["modulus_stress_max_mpa"] = float(override["max_stress_mpa"])
            else:
                sample_params["modulus_stress_min_mpa"] = None
                sample_params["modulus_stress_max_mpa"] = None
        else:
            override = None


        if isinstance(align_override, dict):
            if sample_params is params:
                sample_params = dict(params)
            for key in ("align_mode", "time_offset_s", "strain_start_override_s", "stress_start_override_s"):
                if key in align_override:
                    sample_params[key] = align_override[key]
        else:
            align_override = None
        try:
            sample = analyze_sample(sections[sid], strain_parsed[sid], sample_params, group)
        except Exception as exc:
            sample = {
                "id": sid,
                "group": group,
                "status": "error",
                "messages": [f"处理失败: {exc}"],
                "meta": {},
                "stress": {},
                "strain": {"gauges": [], "anchors": {}, "fusion": params.get("fusion", "median")},
                "metrics": {},
                "fit": None,
                "curve": {},
                "log": [f"[ERROR] {type(exc).__name__}: {exc}"],
            }
        dim = (params.get("sample_dimensions") or {}).get(sid)
        if isinstance(dim, dict) and sample.get("status") != "error":
            try:
                length_mm = float(dim["length_mm"])
                width_mm = float(dim["width_mm"])
                area_mm2 = length_mm * width_mm
                sample.setdefault("meta", {})["dimensions_mm"] = {"length_mm": length_mm, "width_mm": width_mm}
                sample.setdefault("meta", {})["area_source"] = "manual"
                sample.setdefault("log", []).append(
                    f"[INFO] 样品 {sid}: 采用手动尺寸 长 {length_mm:.3f} × 宽 {width_mm:.3f} mm"
                    f"（截面积 {area_mm2:.3f} mm²），已由载荷重新换算应力"
                )
            except (KeyError, TypeError, ValueError):
                pass
        if override is not None and sample.get("status") != "error":
            lo = float(override["min_pct"])
            hi = float(override["max_pct"])
            meta_ov = {"min_pct": lo, "max_pct": hi}
            if "min_stress_mpa" in override and "max_stress_mpa" in override:
                meta_ov["min_stress_mpa"] = float(override["min_stress_mpa"])
                meta_ov["max_stress_mpa"] = float(override["max_stress_mpa"])
                extra = f"、应力 {meta_ov['min_stress_mpa']:.1f}–{meta_ov['max_stress_mpa']:.1f} MPa"
            else:
                extra = ""
            sample.setdefault("meta", {})["modulus_override"] = meta_ov
            sample.setdefault("log", []).append(
                f"[INFO] 本品样品框选弹性区间 应变 {lo:.3f}%–{hi:.3f}%{extra} 用于弹性模量拟合（仅作用于该样品，框外数据不参与拟合）"
            )
        if align_override is not None and sample.get("status") != "error":
            meta_align = dict(align_override)
            sample.setdefault("meta", {})["align_override"] = meta_align
            parts_log = []
            if "align_mode" in meta_align:
                parts_log.append("模式=" + str(meta_align["align_mode"]))
            if "time_offset_s" in meta_align:
                parts_log.append(f"附加偏移={float(meta_align['time_offset_s']):+.2f} s")
            for key, label in (("strain_start_override_s", "应变起点覆盖"), ("stress_start_override_s", "应力载荷起点覆盖")):
                if key in meta_align:
                    val = meta_align[key]
                    parts_log.append(label + "=" + ("自动" if val is None else f"{float(val):.2f} s"))
            sample.setdefault("log", []).append(
                "[INFO] 当前样品使用独立对齐设置: " + "，".join(parts_log) + "（仅作用于该样品）"
            )
        results.append(sample)


    group_names: List[str] = []
    for g in list(group_map.keys()):
        if any(s["group"] == g for s in results):
            group_names.append(g)
    if any(s["group"] == "未分组" for s in results):
        group_names.append("未分组")
    group_stats = []
    for g in group_names:
        members = [s for s in results if s["group"] == g]
        group_stats.append({
            "group": g,
            "color": GROUP_COLORS.get(g, "#64748b"),
            "n": len(members),
            "sample_ids": [s["id"] for s in members],
            "metrics": summarize_group(members),
        })

    elapsed = time.perf_counter() - t0
    return {
        "dataset": {
            "root": str(root),
            "name": root.name,
            "n_stress_files": len(stress_files),
            "n_strain_files": len(strain_files),
            "stress_files": [p.name for p in stress_files],
            "strain_files": [p.name for p in strain_files],
            "matched": order,
            "only_strain": only_strain,
            "only_stress": only_stress,
            "groups": [{"name": g, "members": list(members), "color": GROUP_COLORS.get(g, "#64748b")} for g, members in group_map.items()],
            "log": dataset_log + stress_file_logs + strain_file_logs,
            "elapsed_s": elapsed,
        },
        "params": params,
        "results": results,
        "group_stats": group_stats,
    }


def list_dataset(data_root: str | Path) -> Dict[str, Any]:

    root = Path(data_root)
    if not root.exists():
        return {
            "root": str(root), "exists": False, "stress_files": [],
            "strain_files": [], "matched": [],
            "groups": [{"name": g, "members": list(members), "color": GROUP_COLORS.get(g, "#64748b")} for g, members in DEFAULT_GROUPS.items()],
        }
    disc = discover_files(root)
    strain_names = []
    for p in disc["strain_files"]:
        strain_names.append({"file": p.name, "sample_id": parsers.norm_id(p.stem), "size": p.stat().st_size})
    stress_names = []
    file_dims: Dict[str, Dict[str, float]] = {}
    for p in disc["stress_files"]:
        try:
            sf = parsers.parse_stress_file(p) if p.stat().st_size < 20_000_000 else None
        except Exception:
            sf = None
        if sf:
            for sid, d in (sf.dims or {}).items():
                file_dims[str(sid)] = d
        stress_names.append({
            "file": p.name,
            "size": p.stat().st_size,
            "samples": sorted(sf.sections.keys(), key=_natural_key) if sf else [],
            "meta": sf.meta if sf else {},
        })
    matched = []
    stress_set = set()
    for s in stress_names:
        stress_set.update(s["samples"])
    for s in strain_names:
        s["has_stress"] = s["sample_id"] in stress_set
        d = file_dims.get(s["sample_id"])
        if d:
            s["dims"] = d
        matched.append(s["sample_id"])
    return {
        "root": str(root),
        "exists": root.exists(),
        "stress_files": stress_names,
        "strain_files": strain_names,
        "matched": matched,
        "groups": [{"name": g, "members": list(members), "color": GROUP_COLORS.get(g, "#64748b")} for g, members in DEFAULT_GROUPS.items()],
    }
