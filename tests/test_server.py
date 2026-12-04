import json
import threading
import urllib.error
import urllib.request

import pytest

from e7ge.server import make_server


@pytest.fixture
def server(save_file):
    srv = make_server(save_file, port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", save_file
    srv.shutdown()
    srv.server_close()


def _get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.read()


def test_serves_page_and_overview(server):
    base, _ = server
    status, body = _get(base + "/")
    assert status == 200 and b"E7 Gear Equipper" in body
    status, body = _get(base + "/api/overview")
    data = json.loads(body)
    assert data["heroCount"] == 4


def test_reloads_when_file_changes(server):
    base, path = server
    data = json.loads(path.read_text())
    data["heroes"] = data["heroes"][:1]
    path.write_text(json.dumps(data))
    import os
    os.utime(path, (1, 1))
    assert json.loads(_get(base + "/api/overview")[1])["heroCount"] == 1


def test_missing_file_reports_needs_save(server, tmp_path):
    base, _ = server
    req = urllib.request.Request(base + "/api/save-path", data=json.dumps({"path": str(tmp_path / "nope.json")}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 404


def test_upload_and_cross_origin_refused(server, save_dict):
    base, _ = server
    body = json.dumps(save_dict).encode()
    req = urllib.request.Request(base + "/api/upload", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "X-File-Name": "x.json"})
    assert json.loads(urllib.request.urlopen(req).read())["savePath"] == "x.json (uploaded)"
    bad = urllib.request.Request(base + "/api/upload", data=body, method="POST",
                                 headers={"Origin": "http://evil.example"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(bad)
    assert e.value.code == 403


def test_no_path_traversal(server):
    base, _ = server
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(base + "/../server.py")
    assert e.value.code == 404
