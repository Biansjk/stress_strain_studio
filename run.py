from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _port_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def main() -> int:
    ap = argparse.ArgumentParser(description="应力-应变曲线工作站 Web 应用")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    ap.add_argument("--data", default="", help="数据根目录（默认 data/raw，可指向原始 F: 目录）")
    args = ap.parse_args()
    if args.data:
        os.environ["SSS_DATA_DIR"] = str(Path(args.data).resolve())

    port = args.port
    for _ in range(20):
        if _port_available(args.host, port):
            break
        port += 1
    url = f"http://{args.host}:{port}"
    print("=" * 64)
    print("  Stress-Strain Studio  应力-应变曲线工作站")
    print(f"  访问地址: {url}")
    print("  按 Ctrl+C 停止服务")
    print("=" * 64)
    if not args.no_browser:
        threading.Thread(target=lambda: (time.sleep(1.2), webbrowser.open(url)), daemon=True).start()

    import uvicorn

    uvicorn.run("backend.main:app", host=args.host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
