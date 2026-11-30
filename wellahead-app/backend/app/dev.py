from werkzeug.serving import WSGIRequestHandler, run_simple

from . import create_app


class PrivateRequestHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        # OAuth callback queries carry single-use credentials. Omit request paths.
        self.log("info", "%s (HTTP %s)", self.command, code)


if __name__ == "__main__":
    run_simple("127.0.0.1", 8000, create_app(), request_handler=PrivateRequestHandler)
