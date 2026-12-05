"""Open the installed personal catalog in the default Mac browser."""

import json
import socket
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from app import DEFAULT_HOME


def running():
    client = HTTPConnection("127.0.0.1", 8765, timeout=2)
    try:
        client.request("GET", "/api/status")
        response = client.getresponse()
        if response.status == 200 and json.loads(response.read(256)) == {
            "application": "PokePrints",
            "personal": True,
        }:
            return True
    except ConnectionRefusedError:
        return False
    except (HTTPException, ValueError, TimeoutError, socket.timeout):  # noqa: UP041 - distinct on Mac Python 3.9
        pass
    finally:
        client.close()
    raise RuntimeError(
        "Port 8765 is in use. Close the sample or other server and reopen PokePrints."
    )


def main():
    if not running():
        DEFAULT_HOME.mkdir(parents=True, exist_ok=True)
        log_path = DEFAULT_HOME / "server.log"
        with log_path.open("ab") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).with_name("app.py")),
                    "serve",
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        for _ in range(100):
            if running():
                break
            if process.poll() is not None:
                raise RuntimeError(f"PokePrints could not start. See {log_path}")
            time.sleep(0.1)
        else:
            raise RuntimeError(f"PokePrints is taking longer to start. See {log_path}")
    subprocess.run(["/usr/bin/open", "http://127.0.0.1:8765/"], check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
