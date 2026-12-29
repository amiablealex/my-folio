"""Running as an app inside Home Assistant, opened from its sidebar.

Home Assistant passes each request on from one fixed address, under a path of
its own. It has signed the visitor in, but that isn't taken as a reason to open
anything: my-folio still asks for its own password.
"""

import re

SUPERVISOR = "172.30.32.2"
PREFIX = re.compile(r"/api/hassio_ingress/[\w-]+", re.ASCII)


class Ingress:
    """Answers Home Assistant only, and puts its path in front of every link."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start):
        sender, prefix = environ.get("REMOTE_ADDR"), environ.get("HTTP_X_INGRESS_PATH", "")
        if sender == SUPERVISOR and PREFIX.fullmatch(prefix):
            environ["SCRIPT_NAME"] = prefix
        elif sender != "127.0.0.1" or environ.get("PATH_INFO") != "/healthz":
            start("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"Open my-folio from the Home Assistant sidebar."]
        return self.app(environ, start)
