import math
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ..application import Rejected


class Layout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    columns: int = Field(0, ge=0, le=12)
    gap: int = Field(8, ge=5, le=50)
    rotation: Literal[0, 90, 180, 270] = 0
    layer: Literal[0.12, 0.16, 0.20, 0.24] = 0.20
    walls: int | None = Field(None, ge=1, le=20)
    infill: int | None = Field(None, ge=0, le=100)
    supports: bool = False


def arrange(mesh, count, layout):
    # Preserve the relative spacing of disconnected solids as one STL in grid mode.
    copies = count if layout.columns else 1
    faces = np.frombuffer(mesh, dtype=[("normal", "3f4"), ("v", "(3,3)f4"), ("attr", "u2")], offset=84)
    if len(faces) * copies > 900000:
        raise Rejected("网格面数过多，请使用自动排版", 422)
    batch = np.tile(faces, (copies, 1))
    vertices = batch["v"]
    for _ in range(layout.rotation // 90):
        vertices[..., :2] = vertices[..., [1, 0]] * [-1, 1]
    vertices -= vertices[0].min(axis=(0, 1))
    width, height, _ = vertices[0].max(axis=(0, 1))
    cols = min(copies, layout.columns or 1)
    rows = math.ceil(copies / cols)
    if max(cols * (width + layout.gap), rows * (height + layout.gap)) - layout.gap > 246:
        raise Rejected("排版超过可用区域，请减少件数或调整行列", 422)
    for i, v in enumerate(vertices):
        v += [(i % cols) * (width + layout.gap), (i // cols) * (height + layout.gap), 0]
    return bytes(80) + batch.size.to_bytes(4, "little") + batch.tobytes()
