# 后端镜像：构建上下文为仓库根目录（docker compose 中 context: .），
# 以便同时 COPY backend/ 与唯一权威偏移表 tz/offset_table.json。
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_TRUSTED_HOST=pypi.tuna.tsinghua.edu.cn \
    TZ_TABLE_PATH=/app/tz/offset_table.json

WORKDIR /app

# 先装依赖以利用层缓存
COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# 应用代码与偏移表（单一事实源在仓库根 tz/）
COPY backend/ /app/
COPY tz/offset_table.json /app/tz/offset_table.json

RUN chmod +x /app/entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
