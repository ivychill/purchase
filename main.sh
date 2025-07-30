redis-server /etc/redis/redis.conf &
cd /workspace/purchase
.venv/bin/sqlite_web --host 0.0.0.0 --port 8800 data/memory.db &
uv run main.py &