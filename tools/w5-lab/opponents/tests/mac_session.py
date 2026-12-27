"""Exercise the staged Python context on disposable storage, including a non-APFS drive."""
import ast
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

source = Path(sys.argv[1]) / "mac/prototype.py"
functions = [n for n in ast.parse(source.read_text("utf8")).body if isinstance(n,ast.FunctionDef)
             and n.name in ("opponent_session","digest","verify")]
assert len(functions)==3
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    storage = SimpleNamespace(path=lambda name: root / name)
    scope = dict(globals(), __file__=str(root / "prototype.py"))
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(source), "exec"),scope)
    session = scope["opponent_session"]
    assets = root / "session-assets"
    assets.mkdir()
    module = assets / "RebornOpponents.dll"
    target = root / "Game/Client/Plugins" / module.name
    module.write_bytes(b"fixture")
    (assets / "manifest.json").write_text(json.dumps({"opponents_sha256":scope["digest"](module)}))
    with session(storage):
        assert target.read_bytes() == b"fixture"
    assert not target.exists()
    with patch.object(os,"link",side_effect=OSError("unsupported")):
        try:
            with session(storage):
                assert target.read_bytes()==b"fixture"
                raise RuntimeError("interrupted")
        except RuntimeError:
            pass
    assert not target.exists()
    target.write_bytes(b"unrelated")
    try:
        with session(storage):
            raise AssertionError("foreign plugin accepted")
    except ValueError:
        pass
    assert target.read_bytes()==b"unrelated"
    print("Casual module attach, fallback copy, cleanup and foreign plugin preservation OK")
