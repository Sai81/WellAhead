from argparse import ArgumentParser
from tempfile import TemporaryDirectory

from werkzeug.serving import WSGIRequestHandler, run_simple

from . import create_app


class PrivateRequestHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        # OAuth callback queries carry single-use credentials. Omit request paths.
        self.log("info", "%s (HTTP %s)", self.command, code)


if __name__ == "__main__":
    cli = ArgumentParser()
    cli.add_argument("--port", type=int, default=8000)
    cli.add_argument("--test", action="store_true", help="Run with temporary synthetic data.")
    args = cli.parse_args()
    if args.test:
        with TemporaryDirectory(prefix="wellahead-browser-") as directory:
            app = create_app(
                {"MODE": "test", "DATA_DIR": directory, "TIMEZONE": "America/New_York"}
            )
            run_simple("127.0.0.1", args.port, app, request_handler=PrivateRequestHandler)
    else:
        run_simple("127.0.0.1", args.port, create_app(), request_handler=PrivateRequestHandler)
