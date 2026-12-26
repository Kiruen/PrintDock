import io
import os
import time
from threading import Lock


class Vision:
    def __init__(self):
        self.model = os.getenv("PRINTDOCK_VISION")
        self.lock = Lock()
        self.session = None

    def analyze(self, frame):
        if not self.model:
            return {"detector": "disabled"}
        import numpy as np
        import onnxruntime as ort
        from PIL import Image

        start = time.monotonic()
        with self.lock:
            if self.session is None:
                settings = ort.SessionOptions()
                settings.intra_op_num_threads = 2
                settings.inter_op_num_threads = 1
                settings.enable_cpu_mem_arena = False
                self.session = ort.InferenceSession(
                    self.model, settings, providers=["CPUExecutionProvider"]
                )
            with Image.open(io.BytesIO(frame)) as im:
                if im.width * im.height > 5_000_000:
                    raise ValueError("frame too large")
                rgb = im.convert("RGB").resize((416, 416))
                image = np.asarray(rgb, dtype=np.float32) / 255
            boxes, scores = self.session.run(
                ["boxes", "confs"], {"input": image.transpose(2, 0, 1)[None]}
            )
            idx = int(scores.argmax())
            confidence = float(scores.ravel()[idx])
            if not 0 <= confidence <= 1:
                raise ValueError("invalid confidence")
            grid = rgb.crop((60, 104, 356, 374)).convert("L").resize((24, 18))
            return {
                "detector": "obico-5a6b1be1fa",
                "score": round(confidence, 5),
                "box": [round(float(c), 4) for c in boxes[0, idx, 0]],
                "brightness": round(float(image.mean()), 3),
                "elapsed_ms": int((time.monotonic() - start) * 1000),
                "_grid": list(grid.tobytes()),
            }


class GrowthWatch:
    """Low-change heuristic only. It cannot observe actual nozzle flow."""

    def __init__(self):
        self.key = None
        self.start = 0
        self.reference = []
        self.samples = []
        self.last_digest = None
        self.repeats = 0

    def observe(self, state, result, grid, digest, window):
        ref = state.get("job_ref")
        layer = state.get("layer_num")
        if (
            not ref
            or not layer
            or state.get("gcode_state") != "RUNNING"
            or state.get("stg_cur") != 0
            or not grid
            or result.get("brightness", 0) < 0.07
        ):
            self.__init__()
            return
        if ref != self.key or layer < self.start:
            self.__init__()
            self.key = ref
        if digest == self.last_digest:
            self.repeats += 1
            return "frozen" if self.repeats == 4 else None
        self.repeats = 0
        self.last_digest = digest
        if not self.reference:
            self.reference = grid
            self.start = layer
        self.samples.append(grid)
        self.samples = self.samples[-9:]
        if layer - self.start < window or len(self.samples) < 5:
            return
        median = [sorted(column)[len(self.samples) // 2] for column in zip(*self.samples)]
        fraction = sum(abs(a - b) > 12 for a, b in zip(median, self.reference)) / len(median)
        result.update(change_fraction=round(fraction, 4), comparison_start_layer=self.start)
        self.reference = median
        self.samples = []
        self.start = layer
        if fraction < 0.004:
            return "air_watch"


class Streak:
    def __init__(self):
        self.ref = None
        self.hits = 0
        self.alerted = False
        self.last_normal = None
        self.first = None
        self.last_ts = 0
        self.digest = None

    def observe(self, s, result, digest, now, config):
        ref = s.get("job_ref")
        if ref != self.ref:
            self.__init__()
            self.ref = ref
        layer = s.get("layer_num")
        if (
            not ref
            or not s.get("online")
            or s.get("gcode_state") != "RUNNING"
            or not layer
            or s.get("stg_cur") != 0
            or "score" not in result
            or result.get("brightness", 0) < 0.07
        ):
            self.hits = 0
            return "unrated"
        if now - self.last_ts > config.interval * 3 + 10:
            self.hits = 0
        if digest == self.digest:
            return "unchanged"
        self.digest = digest
        self.last_ts = now
        if result["score"] < config.threshold:
            self.hits = 0
            self.last_normal = layer
            return "normal"
        if not self.hits:
            self.first = layer
        self.hits += 1
        result.update(last_normal=self.last_normal, first_suspect=self.first, hits=self.hits)
        if self.hits >= config.frames and not self.alerted:
            self.alerted = True
            return "alarm"
        return "suspect"
