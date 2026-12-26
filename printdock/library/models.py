"""Read only geometry, object/plate labels and slice metadata; never extract user paths."""

import io
import math
import re
import struct
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring

MAX_BYTES = 48 * 1024 * 1024
IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


def member(z, name, limit=8 * 1024 * 1024):
    if z.getinfo(name).file_size > limit:
        raise ValueError("member limit")
    return z.read(name)


def meta(node):
    return {m.get("key"): m.get("value", "") for m in node.findall("metadata")}


def model_index(z):
    info = {}
    plates = {}
    if "Metadata/model_settings.config" in z.namelist():
        cfg = fromstring(member(z, "Metadata/model_settings.config"))
        for obj in cfg.findall("object"):
            m = meta(obj)
            info[obj.get("id")] = dict(
                name=m.get("name", "")[:192],
                walls=m.get("wall_loops"),
                infill=m.get("sparse_infill_density"),
                modifiers=any(
                    p.get("subtype", "normal_part") != "normal_part" for p in obj.findall("part")
                ),
            )
        for plate in cfg.findall("plate"):
            m = meta(plate)
            for item in plate.findall("model_instance"):
                x = meta(item)
                plates[x.get("object_id"), x.get("instance_id", "0")] = (
                    m.get("plater_id"),
                    m.get("plater_name", "")[:128],
                )
    if "3D/3dmodel.model" not in z.namelist():
        return []
    doc = fromstring(member(z, "3D/3dmodel.model", 16 * 1024 * 1024))
    objects = {o.get("id"): o.get("name", "") for o in doc.findall("{*}resources/{*}object")}
    parts = []
    indexes = {}
    for i, item in enumerate(doc.findall("{*}build/{*}item")):
        key = item.get("objectid")
        n = indexes.get(key, 0)
        indexes[key] = n + 1
        if i >= 2048:
            raise ValueError("part limit")
        if key not in objects or item.get("printable") == "0":
            continue
        plate, title = plates.get((key, str(n)), ("1", ""))
        obj = info.get(key, {})
        parts.append(
            {
                **obj,
                "id": str(i),
                "object_id": key,
                "name": obj.get("name") or objects[key][:192] or f"Object {key}",
                "plate": plate,
                "plate_name": title,
            }
        )
    return parts


def describe(name, data):
    if name.lower().endswith(".stl"):
        binary_mesh(data)
        return "model", [{"id": "0", "name": name, "plate": "1"}], []
    if name.lower().endswith(".gcode"):
        if not re.search(rb"(?m)^G[01] ", data):
            raise ValueError("gcode")
        return "slice", [], []
    if not name.lower().endswith(".3mf"):
        raise ValueError("type")
    with ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > 4000 or len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("members")
        parts = model_index(z)
        labels = []
        if "Metadata/slice_info.config" in z.namelist():
            root = fromstring(member(z, "Metadata/slice_info.config"))
            labels = [s.get("name", "")[:192] for s in root.findall(".//object") if s.get("name")][:1024]
        sliced = any(n.lower().endswith(".gcode") for n in z.namelist())
        if not parts and not sliced:
            raise ValueError("no geometry")
        return ("project" if sliced else "model") if parts else "slice", parts, labels


def binary_mesh(data):
    if (
        len(data) < 134
        or (len(data) - 84) % 50
        or (len(data) - 84) // 50 != struct.unpack_from("<I", data, 80)[0]
    ):
        raise ValueError("binary STL required")
    return (t[3:12] for t in struct.iter_unpack("<12fH", memoryview(data)[84:]))


def transform(node):
    mat = tuple(map(float, node.get("transform", "").split())) or IDENTITY
    if len(mat) != 12:
        raise ValueError("matrix")
    return mat


def apply(v, mat):
    return tuple(sum(v[i] * mat[i * 3 + j] for i in range(3)) + mat[9 + j] for j in range(3))


def triangles(z, part):
    root = "3D/3dmodel.model"
    docs = {}

    def load(name):
        if name not in docs:
            if len(docs) > 16 or sum(z.getinfo(n).file_size for n in [*docs, name]) > 18 * 1024 * 1024:
                raise ValueError("geometry budget")
            doc = fromstring(member(z, name, 18 * 1024 * 1024))
            if doc.get("unit", "millimeter") != "millimeter":
                raise ValueError("unit")
            docs[name] = doc
        return docs[name]

    item = load(root).findall("{*}build/{*}item")[int(part)]
    visits = 0

    def walk(ref, path, chain):
        nonlocal visits
        visits += 1
        if len(chain) > 8 or visits > 128:
            raise ValueError("component limit")
        path = next((v.lstrip("/") for k, v in ref.attrib.items() if k.endswith("}path")), path)
        obj = next(
            o for o in load(path).findall("{*}resources/{*}object") if o.get("id") == ref.get("objectid")
        )
        transforms = [transform(ref), *chain]
        for sub in obj.findall("{*}components/{*}component"):
            yield from walk(sub, path, transforms)
        vertices = []
        for v in obj.findall("{*}mesh/{*}vertices/{*}vertex"):
            xyz = tuple(float(v.attrib[k]) for k in "xyz")
            for m in transforms:
                xyz = apply(xyz, m)
            vertices.append(xyz)
        for face in obj.findall("{*}mesh/{*}triangles/{*}triangle"):
            ids = [int(face.attrib[k]) for k in ("v1", "v2", "v3")]
            if min(ids) < 0:
                raise ValueError("triangle")
            yield tuple(c for i in ids for c in vertices[i])

    yield from walk(item, root, [])


def make_stl(name, data, part):
    output = io.BytesIO()
    output.write(bytes(84))
    low = [math.inf] * 3
    high = [-math.inf] * 3

    def emit(faces):
        for count, t in enumerate(faces, 1):
            if count > 350000 or any(not math.isfinite(v) or abs(v) > 10000 for v in t):
                raise ValueError("mesh limit")
            for i, v in enumerate(t):
                low[i % 3] = min(low[i % 3], v)
                high[i % 3] = max(high[i % 3], v)
            output.write(struct.pack("<12fH", 0, 0, 0, *t, 0))

    if name.lower().endswith(".stl"):
        emit(binary_mesh(data))
    else:
        with ZipFile(io.BytesIO(data)) as z:
            emit(triangles(z, part))
    size = [round(b - a, 3) for a, b in zip(low, high)]
    if min(size) <= 0 or max(size) > 256:
        raise ValueError("dimensions")
    count = (output.tell() - 84) // 50
    output.seek(80)
    output.write(struct.pack("<I", count))
    return output.getvalue(), size
