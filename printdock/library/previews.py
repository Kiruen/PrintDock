"""Local previews only. Never execute toolpaths or extract archive paths."""

import re
from functools import lru_cache
from io import BytesIO
from threading import BoundedSemaphore
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw

from .models import MAX_BYTES, make_stl, member

_workers = BoundedSemaphore(2)


def plates(z):
    return {
        int(m[1]): n for n in z.namelist() if (m := re.fullmatch(r"Metadata/plate_(\d{1,5})\.png", n))
    }


def header_info(data):
    text = data.decode("utf-8", "ignore")
    fields = {}
    for key, pattern in {
        "material": r"^; filament_type = ([A-Za-z0-9 +_-]{1,35})",
        "duration": r"^; model printing time: ([0-9dhms ]{1,32})",
        "layers": r"^; total layer number: (\d{1,6})",
        "height": r"^; layer_height = ([0-9.]{1,8})",
        "walls": r"^; wall_loops = (\d{1,3})",
        "infill": r"^; sparse_infill_density = (\d{1,3}%)",
        "grams": r"^; filament used \[g\]\s*=\s*([0-9.]{1,10})",
        "nozzle": r"^; nozzle_diameter = ([0-9.]{1,6})",
    }.items():
        match = re.search(pattern, text, re.M)
        if match:
            fields[key] = match[1].strip()
    return fields


@lru_cache(1024)
def inspect(path, ext):
    try:
        if ext == "3mf":
            with ZipFile(path) as z:
                nums = sorted(plates(z))
                code = next((n for n in z.namelist() if n.lower().endswith(".gcode")), None)
                info = {}
                if code:
                    with z.open(code) as f:
                        info = header_info(f.read(131072))
                return {
                    **info,
                    "plates": nums,
                    "preview": "plate" if nums else "path" if code else "mesh",
                }
        if ext == "gcode":
            with path.open("rb") as f:
                return {**header_info(f.read(131072)), "preview": "path"}
        return {"preview": "mesh"}
    except (OSError, ValueError, RuntimeError, KeyError):
        return {}


def project(points):
    xy = points @ np.array([[0.866, 0.45], [-0.866, 0.45], [0, -1.0]])
    span = np.ptp(xy, axis=0)
    return (xy - xy.min(axis=0) - span / 2) * 860 / max(1, span.max()) + 480


def geometry(data, name, part):
    blob, _ = make_stl(name, data, part)
    mesh = np.frombuffer(blob, offset=84, dtype=[("n", "3f4"), ("v", "(3,3)f4"), ("a", "u2")])["v"]
    xy = project(mesh.reshape(-1, 3)).reshape(-1, 3, 2)
    depth = mesh.mean(axis=1).sum(axis=1)
    image = Image.new("RGBA", (960, 960))
    draw = ImageDraw.Draw(image)
    for i in np.argsort(depth):
        draw.polygon([tuple(v) for v in xy[i]], fill="#32af93", outline="#1c7568")
    return image


def toolpath(data):
    # Project positive extrusion endpoints, excluding startup purge and travel.
    start = data.find(b"; CHANGE_LAYER")
    moves = re.compile(
        rb"^G[0123] X(-?\d{1,4}(?:\.\d+)?) Y(-?\d{1,4}(?:\.\d+)?)([^\n;]{0,100})|^; (?:CHANGE_LAYER|LAYER_CHANGE)\b",
        re.M,
    )
    points = []
    previous = None
    extrusion = re.compile(rb" E(\d+(?:\.\d+)?|\.\d+)")
    layer = 0
    for m in moves.finditer(data, max(0, start)):
        if m[1] is None:
            layer += 1
            previous = None
            continue
        current = (float(m[1]), float(m[2]), layer)
        amount = extrusion.search(m[3])
        if amount and float(amount[1]) > 0:
            points.extend((previous or current, current))
        previous = current
        if len(points) >= 450000:
            break
    if not points:
        raise ValueError("no extrusion")
    xyz = np.array(points)
    xyz[:, 2] *= float(header_info(data[:131072]).get("height") or 0.2)
    xy = project(xyz)
    image = Image.new("RGBA", (960, 960))
    draw = ImageDraw.Draw(image)
    top = max(1, xyz[:, 2].max())
    for i in range(0, len(points), 2):
        t = xyz[i, 2] / top
        draw.line(
            [tuple(xy[i]), tuple(xy[i + 1])],
            width=5,
            fill=(int(22 + 65 * t), int(109 + 95 * t), int(117 + 73 * t)),
        )
    return image


@lru_cache(96)
def render(path, name, part, plate):
    with _workers:
        image = None
        if name.lower().endswith(".3mf"):
            with ZipFile(path) as z:
                pics = plates(z)
                if pics:
                    src = member(z, pics[plate or min(pics)])
                    with Image.open(BytesIO(src), formats=["PNG"]) as pic:
                        if pic.width * pic.height > 6000000:
                            raise ValueError("image too large")
                        image = pic.convert("RGBA")
                else:
                    code = next((n for n in z.namelist() if n.lower().endswith(".gcode")), None)
                    if code:
                        image = toolpath(member(z, code, MAX_BYTES))
        elif name.lower().endswith(".gcode"):
            image = toolpath(path.read_bytes())
        if image is None:
            image = geometry(path.read_bytes(), name, part)
        image.thumbnail((640, 640), Image.Resampling.LANCZOS)
        buf = BytesIO()
        image.save(buf, "WEBP", quality=87)
        return buf.getvalue()
