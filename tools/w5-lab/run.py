"""Private replay test. Pass absolute paths to a disposable host directory and local inputs."""
from contextlib import ExitStack
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

host, client, loader, record, decks = map(Path, sys.argv[1:])
# Reserve a loopback port without listening, simulating one unavailable process.
with ExitStack() as stack:
    closed = stack.enter_context(socket.socket())
    closed.bind(("127.0.0.1", 0))
    ports = []
    for i in range(2):
        log = host / f"worker-{i}.log"
        stream = stack.enter_context(log.open('wb'))
        process = subprocess.Popen(
            ["dotnet", host / "GwentHost.Core.dll", "--client", client, "--loader", loader,
             "--search-worker", "--port", "0", "--memory-limit", "2048"],
            stdout=stream, stderr=stream)
        stack.callback(process.wait, timeout=10)
        stack.callback(process.terminate)
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            port = re.search(rb"listening (\d+)", log.read_bytes())
            if port:
                ports.append(port[1].decode())
                break
            if process.poll() is not None:
                raise RuntimeError("Search process exited")
            time.sleep(.05)
        else:
            raise TimeoutError("Search start timed out")
    subprocess.run(["dotnet", "exec", "--depsfile", host / "GwentHost.Core.deps.json",
                    "--runtimeconfig", host / "GwentHost.Core.runtimeconfig.json",
                    host / "probe.dll", client, loader, record, ",".join(ports), decks,
                    str(closed.getsockname()[1])], check=True, timeout=120)
