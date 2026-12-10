"""Small adapters for the SHA-256-pinned Gwent AI v0.5.0 release."""
import ast
import base64
import hashlib
import json
from pathlib import Path


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected upstream code around {old!r}")
    return text.replace(old, new, 1)


def apply_tls_delta(original, manifest):
    if hashlib.sha256(original).hexdigest() != manifest["input_sha256"]:
        raise ValueError("Unexpected Restoration mod SHA-256")
    output = b"".join(
        original[op[0]:op[0] + op[1]] if isinstance(op, list)
        else base64.b64decode(op, validate=True)
        for op in manifest["operations"]
    )
    if hashlib.sha256(output).hexdigest() != manifest["output_sha256"]:
        raise ValueError("Patched Restoration mod SHA-256 mismatch")
    return output


def configure_session(text):
    text = replace_once(text, '    LOG_DIR.mkdir(exist_ok=True)',
                        '''    if os.environ.get("REBORN_MAC_RUN_LOGS"):
        LOG_DIR = Path(os.environ["REBORN_MAC_RUN_LOGS"])
    LOG_DIR.mkdir(exist_ok=True)''')
    text = replace_once(text, '    # As the namespace\'s root on Linux,',
                        '''    conf = conf.replace(
        "proxy_ssl_verify off;",
        "proxy_ssl_verify on; proxy_ssl_server_name on; "
        "proxy_ssl_name localhost; proxy_ssl_verify_depth 1; "
        "proxy_ssl_trusted_certificate conf/fake.crt;",
    )
    # As the namespace's root on Linux,''')
    text = replace_once(text, '        print("Local backend ready; networking is isolated from the host.", flush=True)',
                        '        print("Local backend ready on loopback.", flush=True)')
    text = replace_once(text, '            smoke()\n', '''            smoke()
            from reborn_mac_probe import verify_tls
            verify_tls(HTTPS_PORT, 8443)
''')
    text = replace_once(text, '        session.game_environment(args, env)',
                        '''        from reborn_mac_probe import certificate_pin
        env["REBORN_MAC_CERT_SHA256"] = certificate_pin(RUNTIME / "certs/fake.crt")
        session.game_environment(args, env)''')
    text = replace_once(text, '            if endpoints:\n                env["GWENT_SEARCH_WORKERS"] = endpoints',
                        '''            if not endpoints or len(endpoints.split(",")) != args.workers:
                raise RuntimeError("The configured Gwent AI workers are not ready")
            env["GWENT_SEARCH_WORKERS"] = endpoints''')
    # Handles user Ctrl+C using the same cleanup path as SIGTERM.
    text = replace_once(text, '(signal.SIGHUP, signal.SIGTERM)',
                        '(signal.SIGHUP, signal.SIGTERM, signal.SIGINT)')
    ast.parse(text)
    return text


def configure_launcher(text):
    return replace_once(text, '    exec sandbox-exec -D RUNTIME=', '''    if [[ "${1:-}" != --smoke ]]; then
        exec env HOME="$ROOT/.runtime/home" WINEPREFIX="$ROOT/.runtime/wine" \\
          GWENT_WINE_ROOT="$WINE_ROOT" GWENT_SANDBOX=reborn-local-routing \\
          "$ROOT/.venv/bin/python" "$GWENT_SESSION_PROGRAM" "$@"
    fi
    exec sandbox-exec -D RUNTIME=''')


def configure_portable_launcher(text):
    return replace_once(text, '-D GAMES="$ROOT/data/human-games"',
                        '-D GAMES="$(cd "$ROOT/data/human-games" && pwd -P)" '
                        '-D REBORN_LOGS="$REBORN_MAC_RUN_LOGS" '
                        '-D REBORN_HOME="$REBORN_MAC_HOME" -D REBORN_TEMP="$TMPDIR"')


def configure_portable_sandbox(text):
    return replace_once(text, '(subpath (param "GAMES"))',
                        '(subpath (param "GAMES"))\n  (subpath (param "REBORN_LOGS"))'
                        '\n  (subpath (param "REBORN_HOME"))\n  (subpath (param "REBORN_TEMP"))')


def configure_portable_setup(text):
    # The upstream checks and extraction are unchanged. Install to physical
    # renderer paths so mv never overwrites a compatibility link.
    for folder, variable in (("wine-macos", "REBORN_DXVK_WINE"), ("dxvk-macos", "REBORN_DXVK_LIBS")):
        text = text.replace(f'"$LOCAL/{folder}"', f'"${variable}"')
        text = text.replace(f'"$LOCAL/{folder}/', f'"${variable}/')
    return replace_once(text,
                        '"$UV" venv --quiet --python 3.12 "$ROOT/.venv"',
                        '"$UV" venv --quiet --no-python-downloads --python "$REBORN_BOOTSTRAP_PYTHON" "$ROOT/.venv"')


def portable_scripts(ai):
    for name, transform in (
        ("scripts/setup.sh", configure_portable_setup),
        ("scripts/run-local.sh", configure_portable_launcher),
        ("platform/macos/session.sb", configure_portable_sandbox),
    ):
        path = ai / name
        path.write_text(transform(path.read_text(encoding="utf-8")), encoding="utf-8")


def configure_prepare(text):
    start = text.index("if not (runtime / 'certs/fake.key').exists():")
    # Preserve the following server initialisation. Use the same exact-name,
    # non-CA certificate generator used by upstream Windows setup.
    tail = text.index("subprocess.run([str(root", start)
    text = text[:start] + (
        "import selfsigned\n"
        "selfsigned.ensure(runtime / 'certs', hosts=(*hosts, 'localhost'))\n"
        "(runtime / 'certs/fake.key').chmod(0o600)\n"
    ) + text[tail:]
    ast.parse(text)
    return text


def configure_setup(text):
    old = "wine-stable-11.0_1-osx64.tar.xz"
    if text.count(old) != 3:
        raise ValueError("Unexpected upstream Wine download")
    return text.replace(old, "wine-stable-11.0_1-macos-x64.tar.xz")


def apply(root):
    scripts = root / "scripts"
    for filename, transform in (
        ("local_session.py", configure_session), ("run-local.sh", configure_launcher),
        ("setup.sh", configure_setup), ("prepare-local.py", configure_prepare),
    ):
        path = scripts / filename
        path.write_text(transform(path.read_text(encoding="utf-8")), encoding="utf-8")
    probe = Path(__file__).with_name("reborn_mac_probe.py")
    (scripts / probe.name).write_bytes(probe.read_bytes())
    original = root / "dist/GwentBetaRestorationMod.dll"
    manifest = json.loads(Path(__file__).with_name("restoration-tls.delta.json").read_text())
    original.write_bytes(apply_tls_delta(original.read_bytes(), manifest))
