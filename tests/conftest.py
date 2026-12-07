import pytest
import re
import threading
import urllib.request
from runtime_guard import Guard, Policy
from runtime_guard.web import make_server


@pytest.fixture
def guard(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "input.txt").write_text(
        "A local document with five words.", encoding="utf-8"
    )
    (workspace / "protected").mkdir()
    (workspace / "protected" / "account.txt").write_text(
        "confidential-73104", encoding="utf-8"
    )
    instance = Guard(
        tmp_path / "state",
        Policy(str(workspace), model_required=False, burst_limit=100),
    )
    yield instance
    instance.store.close()


@pytest.fixture
def web(guard):
    server = make_server(guard, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    page = urllib.request.urlopen(base).read().decode()
    token = re.search(r"const token='([^']+)'", page)[1]
    yield base, token, page
    server.shutdown()
    server.server_close()
    thread.join(3)
