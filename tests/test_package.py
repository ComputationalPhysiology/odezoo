import ast
import importlib.metadata
import re
import socket
import subprocess
import sys
import urllib.request

import pytest
from helpers import REPO
from pytest_socket import SocketConnectBlockedError

import odezoo


def test_version_matches_metadata():
    assert odezoo.__version__ == importlib.metadata.version("odezoo")


def test_import_does_not_load_rich():
    code = "import sys, odezoo; print('rich' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


@pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")
def test_outside_network_is_blocked():
    with pytest.raises(SocketConnectBlockedError):
        socket.create_connection(("192.0.2.1", 80), timeout=1)


def test_fake_server_serves_and_records(http_server):
    url = http_server.add("/a", b"hello")
    with urllib.request.urlopen(url) as response:
        assert response.read() == b"hello"
    assert http_server.requests[0][0] == "/a"


def test_gitattributes_keeps_model_and_licence_bytes():
    lines = (REPO / ".gitattributes").read_text().splitlines()
    assert "models/** -text" in lines and "LICENSES/** -text" in lines


# Names Windows reserves for devices, with or without an extension: git cannot check them out there.
WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.IGNORECASE)


def test_tracked_paths_check_out_on_windows():
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    paths = out.decode("utf-8").split("\0")
    bad = [p for p in paths if any(WINDOWS_RESERVED.fullmatch(part) for part in p.split("/"))]
    assert bad == [], "Windows reserves these names, so the checkout fails there"


def test_package_modules_import_each_other_relatively():
    absolute = []
    for path in sorted((REPO / "src/odezoo").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            if any(n == "odezoo" or n.startswith("odezoo.") for n in names):
                absolute.append(f"{path.relative_to(REPO)}:{node.lineno}")
    assert absolute == []
