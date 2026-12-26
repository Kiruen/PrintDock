import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from printdock.application import Rejected
from printdock.devices import DeviceError, media
from printdock.library import slicer
from printdock.library.vault import Vault
from printdock.monitoring.service import Monitor


@pytest.mark.parametrize("case", ["ok", "missing", "timeout", "wrong-count", "bad-id", "modifier"])
def test_plate_process(tmp_path, monkeypatch, case):
    monkeypatch.setenv("PRINTDOCK_ORCA", str(tmp_path))
    (tmp_path / "AppRun").touch()
    for kind, name in [
        ("machine", "Bambu Lab P1S 0.4 nozzle"),
        ("process", "0.20mm Standard @BBL X1C"),
        ("filament", "Generic PETG"),
    ]:
        path = tmp_path / "resources/profiles/BBL" / kind
        path.mkdir(parents=True)
        (path / "base.json").write_text(json.dumps({"type": kind}))
        (path / (name + ".json")).write_text(json.dumps({"name": name, "inherits": "base"}))
    v = Vault(tmp_path / "data")
    import struct

    item = v.ingest(
        "piece.stl", bytes(80) + struct.pack("<I12fH", 1, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 3, 0)
    )
    if case == "modifier":
        with v.db() as db:
            db.execute("update assets set parts=?", ('[{"id":"0","modifiers":true}]',))

    def run(args, cwd, **options):
        if case == "timeout":
            raise subprocess.TimeoutExpired(args, 100)
        if case == "missing":
            return Obj(returncode=1)
        assert "piece.stl" in args and options["timeout"] == 100
        with ZipFile(Path(cwd) / "out.3mf", "w") as z:
            z.writestr(
                "Metadata/slice_info.config", "<config><plate><object/><object/></plate></config>"
            )
            z.writestr("Metadata/plate_1.gcode", "G1 X1")
        return Obj(returncode=0)

    monkeypatch.setattr(slicer.subprocess, "run", run)

    def call():
        return slicer.prepare(
            v,
            item["id"],
            "1" if case == "bad-id" else "0",
            1 if case == "wrong-count" else 2,
            "p",
            "P1S",
            "PETG",
        )

    if case == "ok":
        assert call()["recipe"]["copies"] == 2
    else:
        with pytest.raises(Rejected):
            call()


@pytest.mark.parametrize(
    "name,n,idle",
    [
        ("a.3mf", 3, True),
        ("b.3mf", 7, True),
        ("/etc/test.3mf", 3, True),
        ("a.3mf", 3, False),
        ("secret.txt", 3, True),
    ],
)
def test_read_cache(monkeypatch, name, n, idle):
    ftp = Mock()

    class Stream(io.BytesIO):
        def recv(self, n):
            return self.read(n)

    ftp.transfercmd.return_value = Stream(b"abc")
    monkeypatch.setattr(media, "_CardReader", Mock(return_value=ftp))

    def read():
        return media.cache_file(Obj(tls=None), name, n, lambda: idle)

    if name == "a.3mf" and idle:
        assert read() == b"abc"
        ftp.transfercmd.assert_called_once_with("RETR a.3mf")
    else:
        with pytest.raises(DeviceError):
            read()


def test_monitor_observes_dropout_and_terminal(tmp_path):
    fleet = Mock()
    fleet.library.vault = Vault(tmp_path)
    fleet.printers = {"p": Mock()}
    fleet.stop_signal.wait.side_effect = [False, False, False, False, True]
    fleet.state.side_effect = [
        {"online": True, "gcode_state": "RUNNING", "layer_num": 2},
        {"online": False},
        {"online": True, "gcode_state": "RUNNING", "layer_num": 3},
        {"online": True, "gcode_state": "FINISH"},
    ]
    m = Monitor(fleet)
    m.capture = Mock()
    m.loop("p")
    assert [x["kind"] for x in m.timeline("p")["records"]] == ["offline", "restart"]
    assert m.capture.call_count >= 2
