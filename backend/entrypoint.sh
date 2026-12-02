#!/bin/sh
# 后端容器入口：等待 PostgreSQL -> 幂等种子化 -> 启动 uvicorn
set -e

echo "[entrypoint] 等待数据库就绪: ${DATABASE_URL}"
python - <<'PY'
import os
import time
from sqlalchemy import create_engine, text

url = os.environ["DATABASE_URL"]
last = None
for i in range(60):
    try:
        engine = create_engine(url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        print("[entrypoint] 数据库已就绪")
        break
    except Exception as exc:  # noqa: BLE001
        last = exc
        print(f"[entrypoint] 等待数据库... ({i + 1}/60) {exc}")
        time.sleep(2)
else:
    raise SystemExit(f"数据库在限定时间内不可用: {last}")
PY

echo "[entrypoint] 执行幂等种子脚本"
python -m app.seed

echo "[entrypoint] 启动 FastAPI/Uvicorn"
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
