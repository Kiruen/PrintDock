"""One latest-frame slot per active printer. Slow viewers never queue images."""

import threading
import time
from contextlib import closing

from . import media
from .transport import DeviceError


class LiveCamera:
    def __init__(self):
        self.cv = threading.Condition()
        self.worker = None
        self.until = 0
        self.latest = None
        self.pair = None

    def stop(self):
        with self.cv:
            self.pair = self.latest = None
            self.until = 0
            self.cv.notify_all()

    def read(self, pair, after=0, live=True):
        with self.cv:
            if not live and (self.worker is None or self.pair is not pair):
                return None
            if live:
                if self.pair is not pair:
                    self.latest = None
                self.pair = pair
                self.until = time.monotonic() + 6
                if self.worker is None:
                    self.worker = threading.Thread(target=self.run, daemon=True)
                    self.worker.start()

            def ready():
                return self.pair is not pair or (
                    self.latest and self.latest[0] != after and time.monotonic() - self.latest[1] < 1.5
                )

            received = self.cv.wait_for(ready, 0.78 if live else 8)
            if self.pair is not pair:
                raise DeviceError("相机未回传新帧")
            if not received:
                if live:
                    return None
                raise DeviceError("相机未回传新帧")
            return self.latest

    def run(self):
        delay = 0.3
        while True:
            with self.cv:
                if not self.pair or time.monotonic() >= self.until:
                    self.worker = self.latest = None
                    self.cv.notify_all()
                    return
                pair = self.pair
            try:
                with closing(media.frames(pair)) as stream:
                    for jpeg in stream:
                        with self.cv:
                            if self.pair is not pair or time.monotonic() >= self.until:
                                break
                            self.latest = (time.time_ns() // 1000000, time.monotonic(), jpeg)
                            delay = 0.3
                            self.cv.notify_all()
            except DeviceError:
                with self.cv:
                    self.cv.wait_for(lambda: self.pair is not pair, delay)
                delay = min(2, delay * 2)
