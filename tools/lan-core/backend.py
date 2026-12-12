"""Opt-in bootstrap of the unmodified local Gwent AI backend."""
import hashlib
from pathlib import Path
import sys

# Windows uses an embeddable Python with an explicit module search path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from legacy import install_backend_routes


def start(server):
    source = server.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(source).hexdigest() != "354931967f957d44d3e52484dd2931cf09600fcff8db80c8e5e303864a54a258":
        raise ValueError("Expected the pinned Gwent AI 0.5.0 backend source.")
    anchor = "server = ThreadedHTTPServer((BIND_HOST, 8443), GwentHandler)"
    text = source.decode("utf-8")
    if text.count(anchor) != 1:
        raise ValueError("Unexpected backend bootstrap.")
    # Both handler classes are defined by this point.
    text = text.replace(anchor, "install_backend_routes(GwentHandler, InternalHandler)\n" + anchor)
    sys.path.insert(0, str(server.parent))
    exec(compile(text, str(server), "exec"), {
        "__name__": "__main__", "__file__": str(server), "install_backend_routes": install_backend_routes,
    })


if __name__ == "__main__":
    start(Path(sys.argv[1]).resolve())
