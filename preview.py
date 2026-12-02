"""Preview the toolkit's static product page without installing the BeamWeft desktop app."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
from urllib.parse import urlsplit
from zipfile import BadZipFile

from distribute import render_release


PRODUCT_PATH = "/skills/beamweft-agent-toolkit/"


class PreviewHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        request = urlsplit(self.path)
        if request.path in {"/", "/agent-kit", "/agent-kit/"}:
            self.send_response(302)
            self.send_header("Location", PRODUCT_PATH + ("?" + request.query if request.query else ""))
            self.end_headers()
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def guess_type(self, path):
        if str(path).endswith(".pyz"):
            return "application/octet-stream"
        return super().guess_type(path)


def preview(port, *, installer=None, engine_source=None):
    with tempfile.TemporaryDirectory(prefix="beamweft-toolkit-site-") as tmp:
        root = Path(tmp)
        site = root / PRODUCT_PATH.strip("/")
        site.mkdir(parents=True)
        handler = partial(PreviewHandler, directory=str(root))
        with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
            url = f"http://127.0.0.1:{server.server_port}" + PRODUCT_PATH
            render_release(site, url, delivery="preview", installer=installer, engine_source=engine_source)
            print(url, flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=49268, help="Local port. Use 0 for an available port.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--installer", type=Path, help="Preview using a prepared BeamWeft-Agent.pyz")
    source.add_argument("--engine-source", type=Path, help="Source checkout to use when building a new installer")
    args = parser.parse_args()
    try:
        preview(args.port, installer=args.installer, engine_source=args.engine_source)
    except (OSError, ValueError, BadZipFile) as exc:
        parser.exit(1, f"Toolkit preview: {exc}\n")
