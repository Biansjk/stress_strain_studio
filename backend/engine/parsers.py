from __future__ import annotations

import csv
import io
import os
import re
import zipfile
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

from .errors import ProcessingError
from .models import Gauge, StrainFile, StressFile, StressSection


_TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "gbk", "latin-1")


def norm_id(value: Any) -> str:

    s = str(value).strip().strip('"').strip("'")
    s = s.replace("\u3000", " ").replace("\uff0d", "-").replace("\u2013", "-").replace("\u2014", "-")
    s = s.replace("\u2212", "-")
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"-+", "-", s)
    return s


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _to_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float, np.integer, np.floating)):
        v = float(value)
        return v if np.isfinite(v) else None
    s = str(value).strip().strip('"').replace(",", "")
    if s == "":
        return None
    s = s.replace("\u2212", "-")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if np.isfinite(v) else None


def read_text_auto(path: str) -> str:
    last_err: Optional[Exception] = None
    raw = None
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in _TEXT_ENCODINGS:
        try:
            return raw.decode(enc)
        except Exception as exc:
            last_err = exc
    raise ProcessingError(f"无法识别文件编码: {os.path.basename(path)} ({last_err})")


_TIME_TO_S = {
    "s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0,
    "ms": 1e-3, "min": 60.0, "mins": 60.0, "minute": 60.0, "h": 3600.0, "hr": 3600.0,
    "us": 1e-6, "μs": 1e-6, "µs": 1e-6,
}
_LOAD_TO_N = {
    "n": 1.0, "kn": 1000.0, "mn": 1e6, "kg": 9.80665, "kgf": 9.80665,
    "gf": 9.80665e-3, "t": 9806.65, "tf": 9806.65,
}
_STRESS_TO_MPA = {
    "pa": 1e-6, "kpa": 1e-3, "mpa": 1.0, "gpa": 1e3, "n/mm2": 1.0,
    "n/mm²": 1.0, "n/mm^2": 1.0, "kn/mm2": 1e3, "psi": 6.894757e-3, "ksi": 6.894757,
}
_LENGTH_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 1e-3, "μm": 1e-3, "µm": 1e-3, "nm": 1e-6}


def _unit_key(s: Any) -> str:
    u = _clean_cell(s).strip().strip('"').lower()
    u = u.replace(" ", "").replace("（", "(").replace("）", ")")
    return u


def _unit_from_label(label: str) -> str:
    m = re.search(r"[\(\[（【]\s*([^)\]）】]+?)\s*[\)\]）】]", _clean_cell(label))
    return m.group(1).strip() if m else ""


def _convert(value: float, unit: str, table: Dict[str, float], default: float, kind: str, log: List[str], context: str) -> float:
    key = _unit_key(unit)
    if key == "":
        log.append(f"[INFO] {context}: {kind} 未标注单位，按默认换算系数处理")
        return value * default
    if key in table:
        return value * table[key]

    for k, f in table.items():
        if key.startswith(k) and len(key) <= len(k) + 1:
            return value * f
    log.append(f"[WARN] {context}: 无法识别的{kind}单位 '{unit}'，按默认换算系数处理")
    return value * default


_TS_RE = re.compile(
    r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})[- T]+(\d{1,2})[-:](\d{1,2})[-:](\d{1,2})(?:[-.](\d{1,6}))?"
)


def _timestamp_to_seconds(value: Any) -> Optional[float]:

    if value is None:
        return None
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, (int, float, np.integer, np.floating)):
        v = float(value)
        return v if np.isfinite(v) else None
    s = str(value).strip()
    if s == "" or s.lower() == "nan":
        return None
    m = _TS_RE.search(s)
    if not m:

        try:
            return float(s)
        except ValueError:
            return None
    y, mo, d, h, mi, se, frac = m.groups()
    frac = frac or "0"
    micro = int((frac + "000000")[:6])
    try:
        return datetime(int(y), int(mo), int(d), int(h), int(mi), int(se), micro).timestamp()
    except ValueError:
        return None


def _col_letter(index: int) -> str:

    idx = int(index) + 1
    out = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def _format_epoch(epoch: Optional[float]) -> Optional[str]:
    if epoch is None:
        return None
    try:
        return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _find_header_cols(row: List[str]) -> Optional[Dict[str, int]]:

    cols: Dict[str, int] = {}
    for j, cell in enumerate(row):
        c = cell.strip()
        low = c.lower()
        if not c:
            continue
        if "time" in low or "时间" in c:
            cols.setdefault("time", j)
        elif "载荷" in c or "负荷" in c or low in ("load", "force"):
            cols.setdefault("load", j)
        elif "应力" in c or "stress" in low:
            cols.setdefault("stress", j)
        elif "行程" in c or "位移" in c or "displacement" in low or low == "stroke":
            cols.setdefault("stroke", j)
    if "time" in cols and ("load" in cols or "stress" in cols):
        return cols
    return None


def _rows_look_numeric(row: List[str]) -> bool:
    if not row:
        return False
    first = _to_float(row[0])
    return first is not None


def _parse_stress_table(
    rows: List[List[str]],
    header_idx: int,
    cols: Dict[str, int],
    sample_id: str,
    path: str,
    area_override: Optional[float],
    dims: Dict[str, Dict[str, float]],
    summary: Dict[str, float],
    file_log: List[str],
    area_overrides: Optional[Dict[str, float]] = None,
) -> Optional[StressSection]:
    header = rows[header_idx]
    log: List[str] = []

    units_row: Optional[List[str]] = None
    data_start = header_idx + 1
    if data_start < len(rows):
        cand = rows[data_start]
        nonempty = [c for c in cand if c]
        if nonempty and not _rows_look_numeric(cand):

            unit_like = sum(1 for c in nonempty if re.fullmatch(r"[A-Za-zμµ°%²/\^\-\.0-9]+", c.strip()))
            if unit_like >= max(1, int(0.6 * len(nonempty))):
                units_row = cand
                data_start += 1

    def _unit_for(key: str) -> str:
        if key not in cols:
            return ""
        if units_row is not None and cols[key] < len(units_row):
            u = units_row[cols[key]]
            if _unit_key(u):
                return u
        return _unit_from_label(header[cols[key]]) if cols[key] < len(header) else ""

    t_unit = _unit_for("time")
    load_unit = _unit_for("load")
    stress_unit = _unit_for("stress")
    stroke_unit = _unit_for("stroke")

    t_vals: List[float] = []
    load_vals: List[float] = []
    stress_vals: List[float] = []
    stroke_vals: List[float] = []
    idx = data_start
    while idx < len(rows):
        row = rows[idx]
        if not row or all(c == "" for c in row):
            break
        tv = _to_float(row[cols["time"]]) if cols["time"] < len(row) else None
        if tv is None:
            break
        t_vals.append(tv)
        if "load" in cols and cols["load"] < len(row):
            load_vals.append(_to_float(row[cols["load"]]) if _to_float(row[cols["load"]]) is not None else np.nan)
        if "stress" in cols and cols["stress"] < len(row):
            stress_vals.append(_to_float(row[cols["stress"]]) if _to_float(row[cols["stress"]]) is not None else np.nan)
        if "stroke" in cols and cols["stroke"] < len(row):
            sv = _to_float(row[cols["stroke"]])
            stroke_vals.append(sv if sv is not None else np.nan)
        idx += 1

    n = len(t_vals)
    if n < 2:
        file_log.append(f"[WARN] 样品 {sample_id}: 数据行不足，已跳过")
        return None

    t_unit_factor = _TIME_TO_S.get(_unit_key(t_unit), None)
    t_raw = np.asarray(t_vals, dtype=float)
    if t_unit_factor is None:
        if not _unit_key(t_unit):
            file_log.append(f"[INFO] 样品 {sample_id}: 时间列未标注单位，按秒处理")
            t_unit_factor = 1.0
        else:
            file_log.append(f"[WARN] 样品 {sample_id}: 未知时间单位 '{t_unit}'，按秒处理")
            t_unit_factor = 1.0
    t_raw = t_raw * t_unit_factor

    force_n: Optional[np.ndarray] = None
    stress_mpa: Optional[np.ndarray] = None


    manual_area = None
    if area_overrides and sample_id in area_overrides and area_overrides[sample_id]:
        manual_area = float(area_overrides[sample_id])
    area = manual_area if manual_area is not None else area_override
    has_manual_area = manual_area is not None or area_override is not None
    if area is None:
        d = dims.get(sample_id)
        if d and d.get("thickness_mm") and d.get("width_mm"):
            area = float(d["thickness_mm"]) * float(d["width_mm"])
            if "area_mm2" in d and d["area_mm2"]:
                area = float(d["area_mm2"])
    if load_vals:
        lf = _LOAD_TO_N.get(_unit_key(load_unit), None)
        if lf is None:
            if not _unit_key(load_unit):
                file_log.append(f"[INFO] 样品 {sample_id}: 载荷列未标注单位，按 kN 处理")
                lf = 1000.0
            else:
                file_log.append(f"[WARN] 样品 {sample_id}: 未知载荷单位 '{load_unit}'，按 kN 处理")
                lf = 1000.0
        force_n = np.asarray(load_vals, dtype=float) * lf
        if area and area > 0:
            stress_mpa = force_n / area


            if sample_id in summary and not has_manual_area:
                file_max = float(np.nanmax(stress_mpa))
                ref = float(summary[sample_id])
                if ref > 0 and abs(file_max - ref) / ref > 0.01:
                    file_log.append(
                        f"[WARN] 样品 {sample_id}: 计算最大应力 {file_max:.1f} MPa 与文件汇总值 {ref:.1f} MPa 不一致，请检查截面积"
                    )
                elif ref > 0:
                    log.append(f"[INFO] 最大应力校验通过: 计算 {file_max:.1f} MPa ≈ 汇总 {ref:.1f} MPa")
            elif sample_id in summary and has_manual_area:
                file_log.append(
                    f"[INFO] 样品 {sample_id}: 使用手动截面积 {float(area):.3f} mm² 由载荷换算应力，跳过与文件汇总值比对"
                )
        else:
            file_log.append(f"[WARN] 样品 {sample_id}: 缺少截面积，无法由载荷换算应力（可在界面中设置截面积）")
    elif stress_vals:
        sf = _STRESS_TO_MPA.get(_unit_key(stress_unit), 1.0)
        stress_mpa = np.asarray(stress_vals, dtype=float) * sf

    stroke_mm: Optional[np.ndarray] = None
    if stroke_vals:
        sf = _LENGTH_TO_MM.get(_unit_key(stroke_unit), None)
        if sf is None:
            sf = 1.0 if not _unit_key(stroke_unit) else 1.0
        stroke_mm = np.asarray(stroke_vals, dtype=float) * sf


    if stress_mpa is not None:
        good = np.isfinite(t_raw) & np.isfinite(stress_mpa)
        dropped = int(n - good.sum())
        if dropped:
            file_log.append(f"[INFO] 样品 {sample_id}: 移除 {dropped} 行无效数据")
        t_raw = t_raw[good]
        stress_mpa = stress_mpa[good]
        force_n = force_n[good] if force_n is not None else None
        stroke_mm = stroke_mm[good] if stroke_mm is not None else None
        n = len(t_raw)
        if n < 2:
            file_log.append(f"[WARN] 样品 {sample_id}: 有效数据不足，已跳过")
            return None

    if not np.all(np.diff(t_raw) >= 0):
        order = np.argsort(t_raw, kind="stable")
        t_raw = t_raw[order]
        stress_mpa = stress_mpa[order] if stress_mpa is not None else None
        force_n = force_n[order] if force_n is not None else None
        stroke_mm = stroke_mm[order] if stroke_mm is not None else None
        log.append(f"[INFO] 样品 {sample_id}: 时间顺序已排序")

    t0_file = float(t_raw[0])
    t_raw = t_raw - t0_file
    t, clock = reconstruct_time(t_raw, f"样品 {sample_id}", log)

    sec = StressSection(
        sample_id=sample_id,
        path=path,
        t=t,
        t_raw=t_raw,
        force_n=force_n,
        stress_mpa=stress_mpa,
        stroke_mm=stroke_mm,
        area_mm2=area,
        clock=clock,
        meta={"t_file_start_s": t0_file, "n_rows": n},
        log=log,
    )
    return sec


def reconstruct_time(t_raw: np.ndarray, label: str, log: List[str]) -> Tuple[np.ndarray, Dict[str, Any]]:


    t = np.asarray(t_raw, dtype=float)
    n = len(t)
    info: Dict[str, Any] = {
        "quantized": False,
        "n_rows": int(n),
        "n_unique_time_values": int(len(np.unique(np.round(t, 6)))),
        "raw_duration_s": float(t[-1] - t[0]) if n else 0.0,
    }
    if n < 10:
        out = t - t[0]
        info["sample_rate_hz"] = float((n - 1) / out[-1]) if len(out) > 1 and out[-1] > 0 else None
        return out, info
    t = t - t[0]
    diffs = np.diff(t)
    pos = diffs[diffs > 1e-12]
    med_step = float(np.median(pos)) if len(pos) else 0.0
    uniq_ratio = len(np.unique(np.round(t, 6))) / n
    idx = np.arange(n, dtype=float)
    denom = float(np.dot(idx, idx))
    slope = float(np.dot(idx, t) / denom) if denom > 0 else 0.0
    if slope <= 0:
        info["sample_rate_hz"] = None
        return t, info
    resid = t - slope * idx
    max_resid = float(np.max(np.abs(resid)))
    info.update({
        "median_step_s": med_step,
        "unique_ratio": float(uniq_ratio),
        "row_rate_hz": float(1.0 / slope),
        "max_fit_residual_s": max_resid,
    })
    quantized = (med_step > 1.5 * slope) or (uniq_ratio < 0.8)
    if quantized and med_step > 0 and max_resid <= 0.85 * med_step + 1e-9:
        t_hat = slope * idx
        info.update({
            "quantized": True,
            "raw_step_s": med_step,
            "reconstructed_rate_hz": float(1.0 / slope),
            "max_fit_residual_s": max_resid,
        })
        log.append(
            f"[INFO] {label}: 时间列量化步长 {med_step:g} s（{info['n_unique_time_values']}/{n} 个不同时间值），"
            f"已按行采样序号重建时间轴（{1.0/slope:.2f} Hz，最大偏差 {max_resid:.2f} s）"
        )
        return t_hat, info
    if quantized and not (max_resid <= 0.85 * med_step + 1e-9):
        log.append(
            f"[WARN] {label}: 时间列存在量化/重复，但线性拟合残差过大（{max_resid:.2f} s），保留原始时间轴"
        )
    return t, info


def parse_stress_file(
    path: str,
    area_override: Optional[float] = None,
    area_overrides: Optional[Dict[str, float]] = None,
) -> StressFile:


    ext = os.path.splitext(path)[1].lower()
    log: List[str] = []
    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        all_rows: List[List[str]] = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                all_rows.append([_clean_cell(c) for c in row])
            break
        wb.close()
    elif ext == ".xls":
        try:
            import pandas as pd

            df = pd.read_excel(path, header=None)
            all_rows = [[_clean_cell(v) for v in row] for row in df.values.tolist()]
        except Exception as exc:
            raise ProcessingError(f"读取 .xls 应力文件失败（需要 xlrd）: {exc}") from exc
    elif ext in (".csv", ".txt"):
        text = read_text_auto(path)
        all_rows = [[c.strip() for c in row] for row in csv.reader(io.StringIO(text))]
    else:
        raise ProcessingError(f"不支持的应力文件格式: {ext}")

    result = StressFile(path=path)
    stem = norm_id(os.path.splitext(os.path.basename(path))[0])


    for i, row in enumerate(all_rows):
        nonempty = [c for c in row if c]
        if nonempty and nonempty[0] in ("试验名称", "标题") and i + 1 < len(all_rows):
            headers = [c for c in row]
            values = all_rows[i + 1]
            for h, v in zip(headers, values):
                if h:
                    result.meta[h] = v.strip()
            if nonempty[0] == "试验名称":
                result.meta.setdefault("试验类型", "")
        if len(nonempty) >= 2 and nonempty[0] == "形状：" and i + 1 < len(all_rows):
            for h, v in zip(row, all_rows[i + 1]):
                if h:
                    result.meta[h.rstrip("：:")] = v


    i = 0
    while i < len(all_rows):
        row = all_rows[i]
        nonempty = [c for c in row if c]
        if nonempty and "名称" in row[0] and any("厚度" in c for c in nonempty) and any("宽度" in c for c in nonempty):
            header = row
            t_col = next((j for j, c in enumerate(header) if "厚度" in c), None)
            w_col = next((j for j, c in enumerate(header) if "宽度" in c), None)
            g_col = next((j for j, c in enumerate(header) if "标矩" in c or "标距" in c), None)
            j = i + 1

            unit_row: Optional[List[str]] = None
            if j < len(all_rows) and any("单位" in c for c in all_rows[j]):
                unit_row = all_rows[j]
                j += 1
            while j < len(all_rows):
                r = all_rows[j]
                if not r or not r[0]:
                    break
                name = norm_id(r[0])
                if not name or _to_float(r[0]) is not None:
                    break
                th = _to_float(r[t_col]) if t_col is not None and t_col < len(r) else None
                wd = _to_float(r[w_col]) if w_col is not None and w_col < len(r) else None
                gl = _to_float(r[g_col]) if g_col is not None and g_col < len(r) else None
                if th is None or wd is None:
                    break
                th_u = _unit_from_label(header[t_col]) if t_col is not None else ""
                wd_u = _unit_from_label(header[w_col]) if w_col is not None else ""
                th_f = _LENGTH_TO_MM.get(_unit_key(th_u), 1.0)
                wd_f = _LENGTH_TO_MM.get(_unit_key(wd_u), 1.0)
                d = {
                    "thickness_mm": th * th_f,
                    "width_mm": wd * wd_f,
                }
                if gl is not None:
                    d["gauge_length_mm"] = gl
                d["area_mm2"] = d["thickness_mm"] * d["width_mm"]
                result.dims[name] = d
                j += 1
            i = j
            continue

        if nonempty and nonempty[0] == "名称" and any("最大值_应力" in c or "抗压" in c for c in nonempty):
            col = next((j for j, c in enumerate(row) if "最大值_应力" in c or "抗压" in c), None)
            j = i + 1

            while j < len(all_rows):
                r = all_rows[j]
                if not r or not r[0]:
                    j += 1
                    continue
                if r[0].strip() in ("参数", "单位") or ("参数" in r[0]) or ("单位" in r[0]):
                    j += 1
                    continue
                break
            while j < len(all_rows):
                r = all_rows[j]
                if not r or not r[0] or _to_float(r[0]) is not None:
                    break
                val = _to_float(r[col]) if col is not None and col < len(r) else None
                if val is None:
                    break
                result.summary_max_stress[norm_id(r[0])] = val
                j += 1
            i = j
            continue
        i += 1


    i = 0
    clock_seen: Dict[str, Any] = {}
    while i < len(all_rows):
        row = all_rows[i]
        cols = _find_header_cols(row)
        if cols is not None:

            sample = stem
            for k in range(i - 1, max(-1, i - 4), -1):
                r = all_rows[k]
                ne = [c for c in r if c]
                if len(ne) == 1 and _to_float(ne[0]) is None and not re.search(r"[\u4e00-\u9fff]", ne[0]):
                    sample = norm_id(ne[0])
                    break
                if ne and len(ne) > 1:
                    break
            sec = _parse_stress_table(
                all_rows, i, cols, sample, path, area_override,
                result.dims, result.summary_max_stress, result.log, area_overrides,
            )
            if sec is not None:
                if sample in result.sections:
                    result.log.append(f"[WARN] 样品 {sample}: 文件内出现重复的数据块，保留最后一个")
                result.sections[sample] = sec
                if not clock_seen:
                    clock_seen = sec.clock

            j = i + 1
            while j < len(all_rows):
                r = all_rows[j]
                if not r or all(c == "" for c in r):
                    break
                if _find_header_cols(r) is not None:
                    j -= 1
                    break
                if _to_float(r[0]) is None:

                    if j == i + 1 and not _rows_look_numeric(r):
                        j += 1
                        continue
                    break
                j += 1
            i = max(j, i + 1)
            continue
        i += 1

    if not result.sections:
        raise ProcessingError(f"应力文件 {os.path.basename(path)} 中未找到可用的数据块（时间/载荷表头）")
    result.clock_info = clock_seen
    result.log.extend(log)
    result.log.append(f"[INFO] 已从 {os.path.basename(path)} 解析 {len(result.sections)} 个样品数据块")
    return result


_STRAIN_HEADER_KEYS = ("时间", "应变")


def _detect_strain_header(rows: Iterable[List[Any]]) -> Optional[int]:
    for i, row in enumerate(rows):
        texts = [_clean_cell(c) for c in row]
        has_time = any("时间" in t for t in texts)
        has_strain = any(("应变" in t or "strain" in t.lower()) for t in texts)
        if has_time and has_strain:
            return i
    return None


def _parse_strain_rows(
    rows: List[Tuple[Any, ...]],
    header_idx: int,
    sheet_name: str,
    log: List[str],
) -> Optional[Gauge]:
    header = [_clean_cell(c) for c in rows[header_idx]]
    t_col = next((j for j, c in enumerate(header) if "时间" in c), None)
    e_col = next((j for j, c in enumerate(header) if "应变" in c or "strain" in c.lower()), None)
    d_col = next((j for j, c in enumerate(header) if "距离" in c), None)
    if t_col is None or e_col is None:
        return None
    strain_unit_factor = 1.0

    if e_col < len(header) and "micro" in header[e_col].lower():
        strain_unit_factor = 1e-4
    t_abs: List[float] = []
    eps: List[float] = []
    dist: List[float] = []
    for row in rows[header_idx + 1:]:
        if row is None:
            continue
        if t_col >= len(row) or e_col >= len(row):
            continue
        tval = _timestamp_to_seconds(row[t_col])
        eval_ = _to_float(row[e_col])
        if tval is None or eval_ is None:
            continue
        t_abs.append(tval)
        eps.append(eval_ * strain_unit_factor)
        if d_col is not None and d_col < len(row):
            dv = _to_float(row[d_col])
            dist.append(dv if dv is not None else np.nan)
    if len(t_abs) < 2:
        return None
    t_arr = np.asarray(t_abs, dtype=float)
    e_arr = np.asarray(eps, dtype=float)
    d_arr = np.asarray(dist, dtype=float) if dist else None
    order = np.argsort(t_arr, kind="stable")
    if not np.all(np.diff(t_arr) >= 0):
        log.append(f"[INFO] {sheet_name}: 时间戳非递增，已按时间排序")
    t_arr = t_arr[order]
    e_arr = e_arr[order]
    if d_arr is not None:
        d_arr = d_arr[order]

    if len(t_arr) > 1 and np.any(np.diff(t_arr) == 0):
        uniq, inv = np.unique(t_arr, return_inverse=True)
        new_e = np.zeros(len(uniq))
        cnt = np.zeros(len(uniq))
        np.add.at(new_e, inv, e_arr)
        np.add.at(cnt, inv, 1.0)
        new_e /= np.maximum(cnt, 1.0)
        if d_arr is not None:
            new_d = np.zeros(len(uniq))
            np.add.at(new_d, inv, np.nan_to_num(d_arr, nan=0.0))
            new_d /= np.maximum(cnt, 1.0)
            d_arr = new_d
        t_arr, e_arr = uniq, new_e
        log.append(f"[INFO] {sheet_name}: 合并 {int(cnt.sum() - len(uniq))} 个重复时间戳")
    t_rel = t_arr - t_arr[0]
    dt = np.diff(t_rel)
    dt = dt[dt > 0]
    gauge = Gauge(
        name=sheet_name,
        t=t_rel,
        strain_pct=e_arr,
        distance_mm=d_arr,
        wall_start=_format_epoch(float(t_arr[0])),
        wall_end=_format_epoch(float(t_arr[-1])),
        n_rows_read=len(t_rel),
        sample_dt_s=float(np.median(dt)) if len(dt) else 0.0,
        time_col=f"{_col_letter(t_col)} 列 · {header[t_col]}",
        strain_col=f"{_col_letter(e_col)} 列 · {header[e_col]}",
    )
    return gauge


def parse_strain_file(path: str) -> StrainFile:

    ext = os.path.splitext(path)[1].lower()
    stem = norm_id(os.path.splitext(os.path.basename(path))[0])
    result = StrainFile(sample_id=stem, path=path)
    sheets: List[Tuple[str, List[Tuple[Any, ...]], Optional[str]]] = []

    if ext in (".xlsx", ".xlsm"):
        import openpyxl

        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except (zipfile.BadZipFile, KeyError, OSError) as exc:
            raise ProcessingError(f"无法打开应变文件 {os.path.basename(path)}: {exc}") from exc
        for ws in wb.worksheets:
            rows: List[Tuple[Any, ...]] = []
            err: Optional[str] = None
            try:
                for row in ws.iter_rows(values_only=True):
                    rows.append(tuple(row))
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
            sheets.append((ws.title, rows, err))
        try:
            wb.close()
        except Exception:
            pass
    elif ext in (".csv", ".txt"):
        text = read_text_auto(path)
        raw_rows = list(csv.reader(io.StringIO(text)))
        sheets.append((stem, [tuple(r) for r in raw_rows], None))
    elif ext == ".xls":
        try:
            import pandas as pd

            xls = pd.read_excel(path, sheet_name=None, header=None)
            for name, df in xls.items():
                sheets.append((str(name), [tuple(r) for r in df.values.tolist()], None))
        except Exception as exc:
            raise ProcessingError(f"读取 .xls 应变文件失败（需要 xlrd）: {exc}") from exc
    else:
        raise ProcessingError(f"不支持的应变文件格式: {ext}")

    max_end = -np.inf
    for sheet_name, rows, err in sheets:
        if not rows:
            if err:
                result.log.append(f"[WARN] {os.path.basename(path)} / {sheet_name}: 工作表读取失败（{err[:120]}）")
            continue
        header_idx = _detect_strain_header(rows[:10])
        if header_idx is None:
            result.log.append(f"[WARN] {os.path.basename(path)} / {sheet_name}: 未找到时间/应变表头，已跳过")
            continue
        gauge = _parse_strain_rows(rows, header_idx, sheet_name, result.log)
        if gauge is None:
            result.log.append(f"[WARN] {os.path.basename(path)} / {sheet_name}: 有效数据不足，已跳过")
            continue
        if err:
            gauge.complete = False
            gauge.read_error = err
            gauge.reason = f"工作表数据损坏/截断，仅读取到第 {gauge.n_rows_read} 行"
            result.log.append(
                f"[WARN] {os.path.basename(path)} / {sheet_name}: {gauge.reason}；其余数据无法恢复"
            )
        result.gauges.append(gauge)
        result.log.append(
            f"[INFO] {sheet_name}: 读取 {gauge.n_rows_read} 行；{gauge.time_col} / {gauge.strain_col}"
        )
        max_end = max(max_end, float(gauge.t[-1]))

    for gauge in result.gauges:
        if gauge.complete and max_end > 0 and gauge.t[-1] < max_end - max(5.0, 0.01 * max_end):
            gauge.complete = False
            gauge.reason = (
                f"数据在第 {gauge.n_rows_read} 行提前结束（{gauge.t[-1]:.1f} s，其他标距记录到 {max_end:.1f} s）"
            )
            result.log.append(f"[WARN] {os.path.basename(path)} / {gauge.name}: {gauge.reason}")

    if not result.gauges:
        raise ProcessingError(f"应变文件 {os.path.basename(path)} 中没有可用的标距数据")
    return result
