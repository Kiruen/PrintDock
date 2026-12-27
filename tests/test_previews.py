import struct
from io import BytesIO
from zipfile import ZipFile

import pytest
from PIL import Image

from printdock.library.previews import inspect, render, toolpath
from printdock.library.vault import Vault

CODE = b"; filament_type = PETG\n; layer_height = 0.16\n; total layer number: 20\n; CHANGE_LAYER\nG1 X0 Y1\nG1 X20 Y12 E.002\nG1 X100 Y13 E1.4\n"


def test_catalog(tmp_path):
    vault = Vault(tmp_path)
    for i in range(35):
        vault.ingest(f"part{i}.gcode", CODE + str(i).encode())
    results = vault.catalog()
    assert len(results) == 35
    assert results[0]["info"]["height"] == "0.16"
    assert results[0]["info"]["material"] == "PETG"


@pytest.mark.parametrize("kind", ["stl", "gcode", "3mf", "raw"])
def test_preview(tmp_path, kind):
    path = tmp_path / "image"
    name = "asset." + kind
    if kind == "stl":
        path.write_bytes(bytes(80) + struct.pack("<I12fH", 1, 0, 0, 0, 0, 1, 0, 2, 0, 2, 4, 0, 1, 0))
    elif kind == "gcode":
        path.write_bytes(CODE)
    else:
        name = "sample.3mf"
        with ZipFile(path, "w") as z:
            z.writestr("Metadata/plate_1.gcode", CODE)
            if kind == "3mf":
                out = BytesIO()
                Image.new("RGB", (600, 600), "blue").save(out, "PNG")
                z.writestr("Metadata/plate_2.png", out.getvalue())
        if kind == "3mf":
            assert inspect(path, "3mf")["plates"] == [2]
            with pytest.raises(KeyError):
                render(path, name, "0", 9)
    data = render(path, name, "0", 0)
    with Image.open(BytesIO(data)) as im:
        assert im.getbbox() and max(im.size) <= 640
    assert data == render(path, name, "0", 0)


def test_no_extrusion():
    with pytest.raises(ValueError):
        toolpath(b"G1 X10 Y20 E-0.5\n")
