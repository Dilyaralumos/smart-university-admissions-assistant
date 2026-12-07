"""Production entry point behind Railway's HTTPS edge."""
import os
from ipaddress import ip_address

from werkzeug.middleware.proxy_fix import ProxyFix

from app import app


class RailwayClientAddress:
    """Use only the client IP header overwritten by Railway's public edge.

    Enable only on a service reachable through that edge, without a public TCP
    proxy. Do not trust user-supplied X-Forwarded-For chains.
    """

    def __init__(self, application):
        self.application = application

    def __call__(self, environ, start_response):
        value = environ.get("HTTP_X_REAL_IP", "")
        try:
            environ["REMOTE_ADDR"] = str(ip_address(value))
        except ValueError:
            pass
        return self.application(environ, start_response)


application = app
if os.getenv("RAILWAY_PROXY") == "1":
    application = RailwayClientAddress(
        ProxyFix(application, x_for=0, x_proto=1, x_host=0, x_port=0, x_prefix=0)
    )
