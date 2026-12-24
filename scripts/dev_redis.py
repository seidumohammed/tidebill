"""Run a stand-in for Redis on port 6390, for computers without Redis.

    python scripts/dev_redis.py     (with the server's Python environment active)

It speaks the Redis protocol but keeps everything in memory. Use a real Redis on a live server.
"""

from fakeredis import TcpFakeServer

print("Stand-in Redis on redis://127.0.0.1:6390/0. Press Ctrl+C to stop.", flush=True)
TcpFakeServer(("127.0.0.1", 6390), server_type="redis").serve_forever()
