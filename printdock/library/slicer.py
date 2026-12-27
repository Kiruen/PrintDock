import json
import os
import re
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring

from ..application import Rejected
from .layout import arrange
from .models import make_stl, member


def profile(folder, name):
    data = json.loads((folder / (name + ".json")).read_text("utf8"))
    parent = data.pop("inherits", None)
    return {**(profile(folder, parent) if parent else {}), **data}


def settings(root, folder, model, material, part, layout=None):
    base = root / "resources/profiles/BBL"
    machine = profile(base / "machine", f"Bambu Lab {model} 0.4 nozzle")
    process = profile(base / "process", "0.20mm Standard @BBL " + ("X1C" if model == "P1S" else "A1"))
    filament = profile(base / "filament", "Generic " + material + (" @BBL A1" if model == "A1" else ""))
    if re.fullmatch(r"(?:[1-9]|1[0-9]|20)", str(part.get("walls"))):
        process["wall_loops"] = part["walls"]
    if re.fullmatch(r"(?:[0-9]{1,2}|100)%", str(part.get("infill"))):
        process["sparse_infill_density"] = part["infill"]
    if layout:
        process["layer_height"] = str(layout.layer)
        process["enable_support"] = str(int(layout.supports))
        if layout.walls is not None:
            process["wall_loops"] = str(layout.walls)
        if layout.infill is not None:
            process["sparse_infill_density"] = f"{layout.infill}%"
    for p in (machine, process, filament):
        (folder / (p["type"] + ".json")).write_text(json.dumps(p), encoding="utf8")
    return {
        "preset": process["name"],
        "walls": process.get("wall_loops"),
        "infill": process.get("sparse_infill_density"),
    }


def verify(data, count):
    with ZipFile(BytesIO(data)) as z:
        paths = [n for n in z.namelist() if n.endswith(".gcode")]
        if len(paths) != 1:
            raise ValueError("multiple plates")
        cfg = fromstring(member(z, "Metadata/slice_info.config"))
        instances = cfg.findall(".//object")
        if len(instances) != count:
            raise ValueError("wrong copy count")
        with z.open(paths[0]) as f:
            header = f.read(65536).decode("utf8", "ignore")
        if not header or not z.getinfo(paths[0]).file_size:
            raise ValueError("empty")

        def field(pattern):
            found = re.search(pattern, header)
            return found[1].strip() if found else None

        return {
            "copies": len(instances),
            "grams": field(r"filament used \[g\]\s*=\s*([0-9.]+)"),
            "duration": field(r"model printing time:\s*([^;\n]+)"),
        }


def prepare(vault, key, part_id, count, printer, model, material, layout=None):
    if (
        model not in ("P1S", "A1")
        or material not in ("PETG", "PLA")
        or type(count) is not int
        or not 1 <= count <= 12
    ):
        raise Rejected("仅支持 P1S/A1、PLA/PETG、1 至 12 件", 422)
    item = vault.get(key)
    part = next((p for p in item["parts"] if p["id"] == part_id), None)
    if not part or part.get("modifiers"):
        raise Rejected("没有可独立排版的源模型，或包含修改器", 422)
    root = Path(os.environ.get("PRINTDOCK_ORCA", ""))
    if not root.is_absolute() or not (root / "AppRun").is_file():
        raise Rejected("服务器未配置 OrcaSlicer", 503)
    try:
        mesh, size = make_stl(item["name"], (vault.path / key).read_bytes(), part_id)
    except Exception as exc:
        raise Rejected("无法解析该零件的几何数据", 422) from exc
    if size[0] * size[1] * count > 256**2:
        raise Rejected("零件总面积超出单盘", 422)
    recipe = {
        "source": key,
        "part": part_id,
        "part_name": part["name"],
        "printer_id": printer,
        "model": model,
        "material": material,
        "size_mm": size,
        "nozzle_mm": 0.4,
    }
    objects = count
    if layout:
        recipe["layout"] = layout.model_dump()
        if layout.columns or layout.rotation:
            mesh = arrange(mesh, count, layout)
        if layout.columns:
            objects = 1
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        recipe.update(settings(root, folder, model, material, part, layout))
        (folder / "piece.stl").write_bytes(mesh)
        cmd = [
            str(root / "AppRun"),
            "--datadir",
            tmp,
            "--load-settings",
            "machine.json;process.json",
            "--load-filaments",
            "filament.json",
            "--orient",
            "0",
            "--arrange",
            "1",
            "--clone-objects",
            str(objects),
            "--slice",
            "0",
            "--export-3mf",
            "out.3mf",
            "piece.stl",
        ]
        try:
            res = subprocess.run(
                cmd,
                cwd=tmp,
                env={"HOME": tmp, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                capture_output=True,
                timeout=100,
            )
        except subprocess.TimeoutExpired as exc:
            raise Rejected("切片超时", 504) from exc
        out = folder / "out.3mf"
        if res.returncode or not out.is_file():
            raise Rejected(f"切片失败 ({res.returncode})，请检查机型、材料与可打印区域", 422)
        data = out.read_bytes()
        try:
            recipe.update(verify(data, objects))
            recipe.update(objects=objects, copies=count)
        except Exception as exc:
            raise Rejected("产物未通过单盘件数校验", 422) from exc
    return vault.ingest(
        f"{part['name'][:90]}-{model}-{material}-x{count}.gcode.3mf", data, "slicer", recipe=recipe
    )
