"""One process matches the single volume and in-memory rate limiter."""
import os

bind = f"0.0.0.0:{int(os.getenv('PORT', '8080'))}"
workers = 1
worker_class = "gthread"
threads = 4
timeout = 90
graceful_timeout = 30
keepalive = 5
worker_tmp_dir = "/tmp"
max_requests = 1000
max_requests_jitter = 100
accesslog = "-"
errorlog = "-"
# Exclude query strings and cookies from request logs.
access_log_format = '%(h)s %(m)s %(U)s %(s)s'
# HTTPS and client IP are handled explicitly in wsgi.py for Railway.
forwarded_allow_ips = ""
