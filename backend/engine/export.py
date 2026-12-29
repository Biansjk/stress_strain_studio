from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from ..config import APP_VERSION, ALIGN_MODES, GROUP_COLORS, SMOOTHER_LABELS

PARAM_LABELS: Dict[str, str] = {
    "align_mode": "时间对齐模式",
    "strain_start_override_s": "应变起点覆盖 (s，空=自动)",
    "stress_start_override_s": "应力载荷起点覆盖 (s，空=自动)",
    "align_overrides": "按样品对齐设置（模式/偏移/起点覆盖）",
    "time_offset_s": "附加时间偏移 (s)",
    "zero_baseline": "扣除加载前应变基线",
    "fusion": "多标距融合方式",
    "hampel_enabled": "启用 Hampel 去毛刺",
    "hampel_window_s": "Hampel 窗口 (s)",
    "hampel_sigma": "Hampel 阈值 (σ)",
    "strain_smoother": "应变平滑方法",
    "strain_window_s": "应变平滑窗口 (s)",
    "strain_polyorder": "应变 SG 多项式阶数",
    "strain_cutoff_hz": "应变低通截止频率 (Hz)",
    "strain_order": "应变低通阶数",
    "strain_lambda": "应变 Whittaker λ",
    "adaptive_enhance": "全程自适应强化平滑",
    "adaptive_enhance_target_pct": "自适应强化目标残余起伏 RMS (%)",
    "adaptive_enhance_max_lambda": "自适应强化最大 λ",
    "elastic_enhance": "弹性段强化平滑（旧版可选）",
    "elastic_enhance_cutoff_hz": "弹性段强化截止频率 (Hz)",
    "elastic_enhance_order": "弹性段强化滤波器阶数",
    "elastic_enhance_blend": "弹性段末端过渡比例",
    "stress_smoother": "应力平滑方法",
    "stress_window_s": "应力平滑窗口 (s)",
    "stress_polyorder": "应力 SG 多项式阶数",
    "stress_cutoff_hz": "应力低通截止频率 (Hz)",
    "stress_order": "应力低通阶数",
    "stress_lambda": "应力 Whittaker λ",
    "modulus_mode": "弹性模量拟合模式",
    "modulus_window_pct": "自动模量滑窗宽度 (%)",
    "modulus_auto_min_pct": "自动模量搜索下限 (%)",
    "modulus_auto_max_pct": "自动模量搜索上限 (%)",
    "modulus_strain_min_pct": "手动模量区间下限 (%)",
    "modulus_strain_max_pct": "手动模量区间上限 (%)",
    "modulus_stress_min_mpa": "手动模量应力下限 (MPa)",
    "modulus_stress_max_mpa": "手动模量应力上限 (MPa)",
    "modulus_overrides": "按样品弹性模量框选区间（应变+应力，仅该样品）",
    "yield_offset_pct": "规定塑性应变偏移 (%)",
    "toe_correction": "Toe 零点修正",
    "fit_model": "Ramberg-Osgood 模型拟合",
    "sample_dimensions": "按样品长×宽 (mm，面积=长×宽)",
    "area_override_mm2": "截面积覆盖值 (mm²，全局)",
    "modulus_auto_r2_min": "自动模量最小 R²",
}


def _safe_name(text: str) -> str:
    s = str(text)
    for ch in '\\/*?[]:':
        s = s.replace(ch, "_")
    return s[:31]


def _clean_list(values: Any) -> np.ndarray:
    if values is None:
        return np.array([], dtype=float)
    return np.array([np.nan if v is None else float(v) for v in values], dtype=float)


def sample_frame(sample: Dict[str, Any]) -> pd.DataFrame:
    c = sample.get("curve") or {}
    if not c:
        return pd.DataFrame()
    t = _clean_list(c.get("time_s"))
    sig = _clean_list(c.get("stress_mpa"))
    sig_raw = _clean_list(c.get("stress_raw_mpa"))
    e_comp = _clean_list(c.get("strain_comp_pct"))
    e_raw = _clean_list(c.get("strain_comp_raw_pct"))
    data: Dict[str, Any] = {
        "时间_s": t,
        "工程应力_MPa": sig,
        "工程应变_压缩为正_%": e_comp,
        "工程应变_带符号_%": -e_comp,
        "原始工程应力_MPa": sig_raw,
        "原始应变_压缩为正_%": e_raw,
        "真应力_MPa": _clean_list(c.get("true_stress_mpa")),
        "真应变_压缩为正_%": _clean_list(c.get("true_strain_pct")),
    }
    for i, g in enumerate(c.get("gauges", []), start=1):
        name = g.get("name") or f"标距{i}"
        data[f"{name}_平滑_%"] = _clean_list(g.get("strain_comp_pct"))
        data[f"{name}_原始_%"] = _clean_list(g.get("strain_comp_raw_pct"))
    return pd.DataFrame(data)


def metrics_frame(results: List[Dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for s in results:
        m = s.get("metrics") or {}
        st = s.get("stress") or {}
        sn = s.get("strain") or {}
        an = sn.get("anchors") or {}
        j = sn.get("jitter") or {}
        ef = m.get("elastic_fit") or {}
        rows.append({
            "样品": s.get("id"),
            "分组": s.get("group"),
            "状态": s.get("status"),
            "应力文件": (s.get("meta") or {}).get("stress_file"),
            "应变文件": (s.get("meta") or {}).get("strain_file"),
            "应变取值列": ((sn.get("gauges") or [{}])[0] or {}).get("strain_col"),
            "截面积_mm²": (s.get("meta") or {}).get("area_mm2"),
            "弹性模量_E_GPa": m.get("E_GPa"),
            "弹性拟合起点_%": ef.get("e_min_pct"),
            "弹性拟合终点_%": ef.get("e_max_pct"),
            "弹性拟合_R²": ef.get("r2"),
            "规定塑性压缩强度_Rp0.2_MPa": m.get("Rp02_MPa"),
            "Rp0.2对应应变_%": m.get("Rp02_strain_pct"),
            "峰值应力_MPa": m.get("peak_stress_MPa"),
            "峰值应变_%": m.get("peak_strain_pct"),
            "峰值时刻_s": m.get("peak_time_s"),
            "终止应力_MPa": m.get("end_stress_MPa"),
            "终止应变_%": m.get("end_strain_pct"),
            "峰值真应力_MPa": m.get("true_peak_stress_MPa"),
            "峰值真应变_%": m.get("true_peak_strain_pct"),
            "原始峰值应力_MPa": m.get("raw_peak_stress_MPa"),
            "原始最大应变_%": m.get("raw_max_strain_pct"),
            "加载前应变基线_%": (sn.get("gauges") or [{}])[0].get("baseline_pct") if sn.get("gauges") else None,
            "Toe平移_%": sn.get("toe_shift_pct"),
            "对齐模式": an.get("mode"),
            "应变起载点_s": an.get("onset_s"),
            "应变失稳点_s": an.get("break_s"),
            "应力载荷起点_s": an.get("stress_start_s"),
            "应变导数辅助起点_s": an.get("strain_jump_s"),
            "映射后应变起点_s": an.get("mapped_onset_s"),
            "起点差_映射后应变减应力_s": an.get("start_mismatch_s"),
            "建议附加偏移_s": an.get("start_adjust_s"),
            "应力时长_s": (s.get("meta") or {}).get("duration_s"),
            "时间伸缩系数": an.get("scale"),
            "附加时间偏移_s": an.get("time_offset_s"),
            "应变高频残差RMS_%": j.get("strain_residual_std_pct"),
            "应力高频残差RMS_MPa": j.get("stress_residual_std_mpa"),
            "应变平滑抖动下降_%": j.get("strain_jitter_reduction_pct"),
            "应力平滑抖动下降_%": j.get("stress_jitter_reduction_pct"),
            "完整标距数": sn.get("n_complete"),
            "说明": "；".join(s.get("messages") or []),
        })
    return pd.DataFrame(rows)


def group_frame(result: Dict[str, Any]) -> pd.DataFrame:
    rows = []
    for g in result.get("group_stats", []):
        row: Dict[str, Any] = {"分组": g["group"], "样品数": g["n"], "样品": ", ".join(g["sample_ids"])}
        for key, m in g.get("metrics", {}).items():
            row[f"{m['label']}_均值"] = m.get("mean")
            row[f"{m['label']}_标准差"] = m.get("std")
        rows.append(row)
    return pd.DataFrame(rows)


def group_frame_long(result: Dict[str, Any]) -> pd.DataFrame:
    rows = []
    for g in result.get("group_stats", []):
        for key, m in g.get("metrics", {}).items():
            rows.append({
                "分组": g["group"],
                "指标": m["label"],
                "n": m.get("n"),
                "均值": m.get("mean"),
                "标准差": m.get("std"),
                "最小值": m.get("min"),
                "最大值": m.get("max"),
                "原始值": ", ".join(f"{v:.3f}" if isinstance(v, float) else str(v) for v in m.get("values", [])),
            })
    return pd.DataFrame(rows)


def _setup_mpl():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import rcParams

    rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"]
    rcParams["axes.unicode_minus"] = False
    return plt


def _group_color(sample: Dict[str, Any]) -> str:
    return GROUP_COLORS.get(sample.get("group", "未分组"), "#64748b")


def make_figures(result: Dict[str, Any], out_dir: Path) -> List[Path]:
    plt = _setup_mpl()
    out_dir.mkdir(parents=True, exist_ok=True)
    results = [s for s in result.get("results", []) if s.get("status") != "error" and (s.get("curve") or {})]
    written: List[Path] = []
    if not results:
        return written


    fig, ax = plt.subplots(figsize=(9.2, 6.2))
    for s in results:
        e = _clean_list(s["curve"].get("strain_comp_pct"))
        sig = _clean_list(s["curve"].get("stress_mpa"))
        ax.plot(e, sig, lw=1.6, color=_group_color(s), label=f"{s['id']}  {s['group']}")
        m = s.get("metrics") or {}
        if m.get("Rp02_strain_pct") is not None and m.get("Rp02_MPa") is not None:
            ax.plot(m["Rp02_strain_pct"], m["Rp02_MPa"], "o", ms=4, color=_group_color(s), alpha=0.9)
    ax.set_xlabel("压缩应变 ε (%)")
    ax.set_ylabel("工程应力 σ (MPa)")
    ax.set_title("应力–应变曲线（压缩为正，圆点为 Rp0.2）")
    ax.grid(alpha=0.25, ls="--", lw=0.6)
    ax.legend(fontsize=8, ncol=2, frameon=False)
    ax.set_xlim(left=0)
    fig.tight_layout()
    p = out_dir / "应力应变曲线_全部.png"
    fig.savefig(p, dpi=180)
    plt.close(fig)
    written.append(p)


    groups = []
    for s in results:
        if s["group"] not in groups:
            groups.append(s["group"])
    if groups:
        fig, axes = plt.subplots(1, len(groups), figsize=(5.0 * len(groups), 4.4), squeeze=False)
        for ax, g in zip(axes[0], groups):
            members = [s for s in results if s["group"] == g]
            emax = max(float(np.nanmax(_clean_list(s["curve"].get("strain_comp_pct")))) for s in members)
            grid = np.linspace(0, emax, 300)
            curves = []
            for s in members:
                e = _clean_list(s["curve"].get("strain_comp_pct"))
                sig = _clean_list(s["curve"].get("stress_mpa"))
                m = np.isfinite(e) & np.isfinite(sig)
                if m.sum() < 3:
                    continue
                y = np.interp(grid, e[m], sig[m], left=np.nan, right=np.nan)
                curves.append(y)
            color = GROUP_COLORS.get(g, "#64748b")
            if curves:
                import warnings as _warnings

                arr = np.vstack(curves)
                with _warnings.catch_warnings():
                    _warnings.simplefilter("ignore", category=RuntimeWarning)
                    mean = np.nanmean(arr, axis=0)
                    std = np.nanstd(arr, axis=0, ddof=1) if len(curves) > 1 else np.zeros_like(mean)
                ok = np.isfinite(mean)
                if ok.any():
                    ax.fill_between(grid[ok], (mean - std)[ok], (mean + std)[ok], color=color, alpha=0.16, lw=0)
                    ax.plot(grid[ok], mean[ok], color=color, lw=2.0, label=f"均值 ± 标准差 (n={len(curves)})")
                for s in members:
                    e = _clean_list(s["curve"].get("strain_comp_pct"))
                    sig = _clean_list(s["curve"].get("stress_mpa"))
                    ax.plot(e, sig, color=color, lw=0.8, alpha=0.4, ls="--")
            ids_txt = ", ".join(s["id"] for s in members)
            ax.set_title(f"{g}  (n={len(members)}: {ids_txt})", fontsize=10)
            ax.set_xlabel("压缩应变 ε (%)")
            ax.set_ylabel("工程应力 σ (MPa)")
            ax.grid(alpha=0.25, ls="--", lw=0.6)
            ax.legend(fontsize=8, frameon=False)
        fig.tight_layout()
        p = out_dir / "应力应变曲线_分组.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        written.append(p)


    if len(groups) >= 1:
        metric_defs = [
            ("E_GPa", "弹性模量 E (GPa)"),
            ("Rp02_MPa", "Rp0.2 (MPa)"),
            ("peak_stress_MPa", "峰值应力 (MPa)"),
        ]
        fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.2))
        for ax, (key, label) in zip(axes, metric_defs):
            means, stds, xs, cols = [], [], [], []
            for i, g in enumerate(groups):
                vals = []
                for s in results:
                    if s["group"] == g:
                        v = (s.get("metrics") or {}).get(key)
                        if v is not None and np.isfinite(v):
                            vals.append(v)
                if vals:
                    xs.append(i)
                    means.append(float(np.mean(vals)))
                    stds.append(float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0)
                    cols.append(GROUP_COLORS.get(g, "#64748b"))

                for s in results:
                    if s["group"] == g and (s.get("metrics") or {}).get(key) is not None:
                        ax.plot(i + 0.12, s["metrics"][key], "o", ms=4, color="#0f172a", alpha=0.55)
            if xs:
                ax.bar(xs, means, yerr=stds, capsize=4, color=cols, alpha=0.85, width=0.55, edgecolor="white")
                tops = [m + s for m, s in zip(means, stds)]
                for i, v, t in zip(xs, means, tops):
                    ax.text(i, t, f"{v:.1f}", ha="center", va="bottom", fontsize=8)
                ax.set_ylim(top=max(tops) * 1.16 if tops and max(tops) > 0 else None)
            ax.set_xticks(range(len(groups)))
            ax.set_xticklabels(groups, fontsize=8)
            ax.set_title(label, fontsize=10)
            ax.grid(axis="y", alpha=0.25, ls="--", lw=0.6)
        fig.tight_layout()
        p = out_dir / "分组力学性能对比.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        written.append(p)


    n = len(results)
    ncols = 2
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(12.5, 2.9 * nrows), squeeze=False)
    for ax, s in zip(axes.flat, results):
        c = s["curve"]
        t = _clean_list(c.get("time_s"))
        sig = _clean_list(c.get("stress_mpa"))
        e = _clean_list(c.get("strain_comp_pct"))
        ax.plot(t, sig, color="#1d4ed8", lw=1.2, label="应力 (MPa)")
        ax.set_ylabel("应力 (MPa)", color="#1d4ed8")
        ax.tick_params(axis="y", colors="#1d4ed8")
        ax.set_xlabel("对齐后时间 (s)")
        ax2 = ax.twinx()
        ax2.plot(t, e, color="#dc2626", lw=1.0, label="压缩应变 (%)")
        ax2.set_ylabel("压缩应变 (%)", color="#dc2626")
        ax2.tick_params(axis="y", colors="#dc2626")
        ax.set_title(f"{s['id']} [{s['group']}] 对齐诊断：时间伸缩 {s['strain']['anchors'].get('scale', 1):.3f}", fontsize=9)
        ax.grid(alpha=0.2, ls="--", lw=0.5)
    for ax in list(axes.flat)[n:]:
        ax.axis("off")
    fig.tight_layout()
    p = out_dir / "对齐诊断_应力与应变.png"
    fig.savefig(p, dpi=160)
    plt.close(fig)
    written.append(p)
    return written


def _style_sheet(writer, sheet_name: str, df: pd.DataFrame, freeze: str = "A2") -> None:
    try:
        ws = writer.sheets[sheet_name]
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter

        header_fill = PatternFill("solid", fgColor="E8EEF9")
        for cell in ws[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.freeze_panes = freeze
        if len(df):
            ws.auto_filter.ref = ws.dimensions
        for j, col in enumerate(df.columns, start=1):
            try:
                max_len = max([len(str(col))] + [len(str(v)) for v in df[col].head(200).tolist() if v is not None])
            except Exception:
                max_len = len(str(col))
            ws.column_dimensions[get_column_letter(j)].width = min(max(10, max_len + 2), 42)
    except Exception:
        pass


def export_dataset(result: Dict[str, Any], out_dir: str | Path, formats: Iterable[str] = ("xlsx", "csv", "figures", "json")) -> Dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    formats = set(formats)
    files: List[Dict[str, Any]] = []
    results = result.get("results", [])
    params = result.get("params", {})
    ds = result.get("dataset", {})


    if "csv" in formats:
        cdir = out / "curves"
        cdir.mkdir(parents=True, exist_ok=True)
        for s in results:
            if s.get("status") == "error" or not s.get("curve"):
                continue
            df = sample_frame(s)
            p = cdir / f"{_safe_name(s['id'])}_stress_strain.csv"
            df.to_csv(p, index=False, encoding="utf-8-sig")
            files.append({"name": f"curves/{p.name}", "path": str(p), "kind": "csv"})


    if "xlsx" in formats:
        xlsx_path = out / "应力应变处理结果.xlsx"
        mf = metrics_frame(results)
        gf = group_frame_long(result)
        info_rows = [
            ("软件版本", APP_VERSION),
            ("数据目录", ds.get("root")),
            ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            ("样品数量", len(results)),
            ("应力文件", "；".join(ds.get("stress_files", []))),
            ("应变文件", "；".join(ds.get("strain_files", []))),
            ("对齐模式", ALIGN_MODES.get(params.get("align_mode"), params.get("align_mode"))),
            ("应变平滑", SMOOTHER_LABELS.get(params.get("strain_smoother"), params.get("strain_smoother"))),
            ("应力平滑", SMOOTHER_LABELS.get(params.get("stress_smoother"), params.get("stress_smoother"))),
            ("应变类型", "工程应力–工程应变（压缩为正）；真应力/真应变按体积不变、均匀变形近似换算"),
            ("应变取值列", "各工作表 G 列「应变值（%）」（按表头“应变”自动识别），时间取 B 列；压缩取绝对值；失稳点之后的数据不采用"),
            ("多标距融合", params.get("fusion")),
            ("弹性模量", "自动滑窗（0.4%窗宽，R²≥阈值中取最大斜率）或手动区间线性拟合"),
            ("注意事项", "起载点与失稳点由算法自动识别；异频采集采用线性时间映射对齐，可在界面切换对齐模式或设置偏移"),
        ]
        info_df = pd.DataFrame(info_rows, columns=["项目", "内容"])
        params_df = pd.DataFrame(
            [{"参数": k, "中文说明": PARAM_LABELS.get(k, k), "取值": json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}
             for k, v in params.items()],
            columns=["参数", "中文说明", "取值"],
        )
        log_rows = []
        for s in results:
            for m in s.get("messages", []):
                log_rows.append({"样品": s["id"], "级别": "WARN", "内容": m})
            for line in s.get("log", []):
                level = "WARN" if "[WARN]" in line else ("ERROR" if "[ERROR]" in line else "INFO")
                log_rows.append({"样品": s["id"], "级别": level, "内容": line})
        for line in ds.get("log", []):
            level = "WARN" if "[WARN]" in line else ("ERROR" if "[ERROR]" in line else "INFO")
            log_rows.append({"样品": "-", "级别": level, "内容": line})
        log_df = pd.DataFrame(log_rows, columns=["样品", "级别", "内容"])
        used_names: Dict[str, int] = {}
        with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
            info_df.to_excel(writer, sheet_name="说明", index=False)
            _style_sheet(writer, "说明", info_df)
            mf.to_excel(writer, sheet_name="指标汇总", index=False)
            _style_sheet(writer, "指标汇总", mf)
            gf.to_excel(writer, sheet_name="分组统计", index=False)
            _style_sheet(writer, "分组统计", gf)
            params_df.to_excel(writer, sheet_name="处理参数", index=False)
            _style_sheet(writer, "处理参数", params_df)
            for s in results:
                if s.get("status") == "error" or not s.get("curve"):
                    continue
                df = sample_frame(s)
                base = _safe_name(s["id"])
                name = base if base not in used_names else f"{base[:27]}_{used_names[base] + 1}"
                used_names[base] = used_names.get(base, 0) + 1
                df.to_excel(writer, sheet_name=name, index=False)
                _style_sheet(writer, name, df)
            log_df.to_excel(writer, sheet_name="日志", index=False)
            _style_sheet(writer, "日志", log_df)
        files.append({"name": xlsx_path.name, "path": str(xlsx_path), "kind": "xlsx"})


    if "figures" in formats:
        figs = make_figures(result, out / "figures")
        for p in figs:
            files.append({"name": f"figures/{p.name}", "path": str(p), "kind": "figure"})


    if "json" in formats:
        from .jsonutil import json_safe

        jp = out / "analysis_result.json"
        with open(jp, "w", encoding="utf-8") as fh:
            json.dump(json_safe({**result, "version": APP_VERSION}), fh, ensure_ascii=False, indent=1, allow_nan=False)
        files.append({"name": jp.name, "path": str(jp), "kind": "json"})

    return {"dir": str(out), "files": files, "generated_at": datetime.now().isoformat(timespec="seconds")}
