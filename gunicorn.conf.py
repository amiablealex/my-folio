import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8330')}"  # inside the container only
# One worker, because sign-ins and keys live in its memory. Threads share it.
workers = 1
threads = 4
worker_class = "gthread"
worker_tmp_dir = "/tmp"  # noqa: S108  kept in memory by compose.yaml
timeout = 120
graceful_timeout = 20
control_socket_disable = True
accesslog = None
