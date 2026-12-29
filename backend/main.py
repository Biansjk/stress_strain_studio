from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import (
    ALIGN_MODES,
    DATA_DIR,
    DEFAULT_GROUPS,
    DEFAULT_PARAMS,
    FRONTEND_DIR,
    GROUP_COLORS,
    OUTPUT_DIR,
    SMOOTHER_LABELS,
    UPLOAD_DIR,
    merge_params,
)
from .engine.errors import ProcessingError
from .engine.export import PARAM_LABELS, export_dataset
from .engine.jsonutil import json_safe
from .engine.pipeline import analyze_dataset, clear_cache, list_dataset

APP_VERSION = "2.0.0"
UPLOAD_STRESS = UPLOAD_DIR / "应力数据"
UPLOAD_STRAIN = UPLOAD_DIR / "应变数据"
for _d in (DATA_DIR, UPLOAD_DIR, UPLOAD_STRESS, UPLOAD_STRAIN, OUTPUT_DIR):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

app = FastAPI(title="Stress-Strain Studio", version=APP_VERSION)
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class AnalyzeRequest(BaseModel):
    source: str = "raw"
    data_dir: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    samples: Optional[List[str]] = None


class ExportRequest(AnalyzeRequest):
    formats: List[str] = Field(default_factory=lambda: ["xlsx", "csv", "figures"])


def _resolve_root(source: str, data_dir: Optional[str]) -> Path:
    if data_dir:
        return Path(data_dir)
    if source == "uploads":
        return UPLOAD_DIR
    return DATA_DIR


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, ProcessingError):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    ico = FRONTEND_DIR / "favicon.svg"
    if ico.exists():
        return FileResponse(ico)
    raise HTTPException(status_code=404)


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "data_dir": str(DATA_DIR),
        "upload_dir": str(UPLOAD_DIR),
        "output_dir": str(OUTPUT_DIR),
    }


@app.get("/api/config")
def api_config() -> Dict[str, Any]:
    return {
        "version": APP_VERSION,
        "default_params": DEFAULT_PARAMS,
        "groups": [{"name": g, "members": list(m), "color": GROUP_COLORS.get(g, "#64748b")} for g, m in DEFAULT_GROUPS.items()],
        "align_modes": [{"value": k, "label": v} for k, v in ALIGN_MODES.items()],
        "smoothers": [{"value": k, "label": v} for k, v in SMOOTHER_LABELS.items()],
        "param_labels": PARAM_LABELS,
        "data_dir": str(DATA_DIR),
        "upload_dir": str(UPLOAD_DIR),
    }


@app.get("/api/dataset")
def api_dataset(source: str = Query("raw")) -> JSONResponse:
    root = _resolve_root(source, None)
    try:
        listing = list_dataset(root)
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    listing["source"] = source
    listing["has_uploads"] = UPLOAD_DIR.exists() and any(UPLOAD_DIR.rglob("*.*"))
    return JSONResponse(json_safe(listing))


@app.post("/api/analyze")
def api_analyze(req: AnalyzeRequest) -> JSONResponse:
    root = _resolve_root(req.source, req.data_dir)
    try:
        result = analyze_dataset(root, req.params, sample_ids=req.samples, groups=DEFAULT_GROUPS)
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    return JSONResponse(json_safe(result))


@app.post("/api/export")
def api_export(req: ExportRequest) -> JSONResponse:
    root = _resolve_root(req.source, req.data_dir)
    try:
        result = analyze_dataset(root, req.params, sample_ids=req.samples, groups=DEFAULT_GROUPS)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = OUTPUT_DIR / "exports" / stamp
        idx = 1
        while out_dir.exists():
            idx += 1
            out_dir = OUTPUT_DIR / "exports" / f"{stamp}_{idx}"
        formats = [f for f in req.formats if f in ("xlsx", "csv", "figures", "json")]
        if not formats:
            formats = ["xlsx"]
        exp = export_dataset(result, out_dir, formats)
        base = OUTPUT_DIR.resolve()
        files = []
        for f in exp["files"]:
            rel = Path(f["path"]).resolve().relative_to(base).as_posix()
            files.append({
                "name": f["name"],
                "kind": f["kind"],
                "size": Path(f["path"]).stat().st_size,
                "url": "/api/download?path=" + quote(rel),
            })
        return JSONResponse(json_safe({
            "ok": True,
            "dir": str(out_dir),
            "files": files,
            "n_samples": len(result.get("results", [])),
        }))
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc


@app.get("/api/download")
def api_download(path: str = Query(...)) -> FileResponse:
    base = OUTPUT_DIR.resolve()
    target = (OUTPUT_DIR / path).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="非法下载路径") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(target, filename=target.name)


@app.post("/api/upload")
async def api_upload(kind: str = Form(...), files: List[UploadFile] = File(...)) -> JSONResponse:
    if kind not in ("stress", "strain"):
        raise HTTPException(status_code=400, detail="kind 必须为 stress 或 strain")
    target_dir = UPLOAD_STRESS if kind == "stress" else UPLOAD_STRAIN
    target_dir.mkdir(parents=True, exist_ok=True)
    saved: List[str] = []
    errors: List[str] = []
    for f in files:
        name = Path(f.filename or "").name
        ext = Path(name).suffix.lower()
        allowed = (".csv", ".xlsx", ".xlsm", ".xls", ".txt")
        if not name or ext not in allowed:
            errors.append(f"{name or '(空文件名)'}: 不支持的格式")
            continue
        dest = target_dir / name
        data = await f.read()
        if len(data) == 0:
            errors.append(f"{name}: 空文件")
            continue
        dest.write_bytes(data)
        saved.append(name)
    clear_cache()
    return JSONResponse(json_safe({"saved": saved, "errors": errors, "kind": kind}))


@app.post("/api/uploads/clear")
def api_clear_uploads() -> Dict[str, Any]:
    if UPLOAD_DIR.exists():
        for child in UPLOAD_DIR.iterdir():
            try:
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
            except OSError:
                pass
    clear_cache()
    return {"ok": True}


@app.delete("/api/upload")
def api_delete_upload(kind: str = Query(...), name: str = Query(...)) -> Dict[str, Any]:
    if kind not in ("stress", "strain"):
        raise HTTPException(status_code=400, detail="kind 必须为 stress 或 strain")
    target_dir = UPLOAD_STRESS if kind == "stress" else UPLOAD_STRAIN
    target = (target_dir / Path(name).name).resolve()
    try:
        target.relative_to(target_dir.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="非法路径") from exc
    if target.is_file():
        target.unlink()
    clear_cache()
    return {"ok": True}


@app.get("/api/exports")
def api_exports() -> JSONResponse:

    base = OUTPUT_DIR / "exports"
    items: List[Dict[str, Any]] = []
    if base.exists():
        for d in sorted([p for p in base.iterdir() if p.is_dir()], reverse=True)[:15]:
            files = []
            for f in sorted(d.rglob("*")):
                if f.is_file():
                    rel = f.resolve().relative_to(OUTPUT_DIR.resolve()).as_posix()
                    files.append({
                        "name": f.relative_to(d).as_posix(),
                        "size": f.stat().st_size,
                        "url": "/api/download?path=" + quote(rel),
                    })
            items.append({"dir": d.name, "files": files})
    return JSONResponse(json_safe({"items": items}))
