"""Bounded, on-demand reads. No model uploads, deleting or camera recording."""

import ftplib
import socket
import struct
import time
from contextlib import closing

from .transport import DeviceError, Pairing


def _read(sock, size, deadline):
    data = bytearray()
    while len(data) < size:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        sock.settimeout(remaining)
        part = sock.recv(size - len(data))
        if not part:
            raise DeviceError("Incomplete camera frame")
        data.extend(part)
    return bytes(data)


def camera(pair: Pairing) -> bytes:
    with closing(frames(pair)) as stream:
        return next(stream)


def frames(pair: Pairing):
    auth = struct.pack("<IIII32s32s", 64, 0x3000, 0, 0, b"bblp", pair.code.encode("ascii"))
    try:
        with (
            socket.create_connection((pair.ip, 6000), timeout=4) as raw,
            pair.tls.wrap_socket(raw, server_hostname=pair.serial) as sock,
        ):
            sock.sendall(auth)
            while True:
                deadline = time.monotonic() + 7
                (length,) = struct.unpack_from("<I", _read(sock, 16, deadline))
                if not 5 <= length <= 4 * 1024 * 1024:
                    raise DeviceError("Invalid camera frame size")
                jpeg = _read(sock, length, deadline)
                if not jpeg.startswith(b"\xff\xd8\xff") or not jpeg.endswith(b"\xff\xd9"):
                    raise DeviceError("Invalid camera JPEG")
                yield jpeg
    except OSError:
        raise DeviceError("Local camera unavailable") from None


class _CardReader(ftplib.FTP_TLS):
    """The printer expects implicit TLS on port 990 and data session reuse."""

    def open_card(self, pair: Pairing):
        self.host = pair.serial
        with socket.create_connection((pair.ip, 990), self.timeout) as raw:
            self.af = raw.family
            self.sock = self.context.wrap_socket(raw, server_hostname=self.host)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.getresp()
        self.login("bblp", pair.code)
        self.prot_p()

    def ntransfercmd(self, cmd, rest=None):
        if (
            (cmd != "LIST" and cmd != getattr(self, "approved_read", None))
            or rest is not None
            or not self._prot_p
        ):
            raise DeviceError("Only encrypted directory listing is supported")
        raw, size = ftplib.FTP.ntransfercmd(self, cmd)
        with raw:
            secure = self.context.wrap_socket(raw, server_hostname=self.host, session=self.sock.session)
        return secure, size

    def entries(self):
        # Some firmware closes the data connection without SSL close_notify.
        # Consume the final FTP completion reply rather than waiting for unwrap.
        self.voidcmd("TYPE I")
        results = []
        deadline = time.monotonic() + 8
        with self.transfercmd("LIST") as conn, conn.makefile("rb") as stream:
            for _ in range(4097):
                line = stream.readline(2049)
                if not line:
                    break
                if len(line) > 2048 or time.monotonic() > deadline:
                    raise DeviceError("Directory listing exceeded read limits")
                entry = _entry(line.decode("utf-8", "replace").rstrip("\r\n"))
                if entry:
                    results.append(entry)
            else:
                raise DeviceError("Directory contains too many entries")
        self.voidresp()
        return results


def _entry(line):
    # UNIX LIST: mode links owner group bytes month day year-or-time name.
    fields = line.split(None, 8)
    if len(fields) != 9 or fields[0][0] not in "d-":
        return None
    name = fields[-1]
    if name in (".", "..") or "/" in name or "\\" in name or not name.isprintable():
        return None
    directory = fields[0].startswith("d")
    size = int(fields[4]) if not directory and fields[4].isdecimal() else None
    return {
        "name": name,
        "directory": directory,
        "size": size,
        "modified": " ".join(fields[5:8]),
    }


def validate_folder(folder):
    if (
        not isinstance(folder, str)
        or len(folder) > 512
        or not folder.startswith("/")
        or "\\" in folder
        or not folder.isprintable()
        or any(part in (".", "..") for part in folder.split("/"))
    ):
        raise DeviceError("Invalid SD card folder")
    return "/" + "/".join(part for part in folder.split("/") if part)


def files(pair: Pairing, folder: str) -> list[dict]:
    path = validate_folder(folder)
    try:
        with closing(_CardReader(context=pair.tls, timeout=5)) as ftp:
            ftp.open_card(pair)
            if path != "/":
                ftp.cwd(path)
            return ftp.entries()
    except ftplib.all_errors:
        raise DeviceError("Local SD directory unavailable") from None


def upload_plate(pair, name, data, check):
    import re

    if not re.fullmatch(r"dock-[0-9a-f]{16}\.3mf", name):
        raise DeviceError("非法文件名")
    try:
        with closing(_CardReader(context=pair.tls, timeout=8)) as ftp:
            ftp.open_card(pair)
            ftp.cwd("/cache")
            ftp.voidcmd("TYPE I")
            ftp.approved_read = "STOR " + name
            with ftp.transfercmd(ftp.approved_read) as stream:
                for i in range(0, len(data), 65536):
                    check()
                    stream.sendall(data[i : i + 65536])
            ftp.voidresp()
        if cache_file(pair, name, len(data), check) != data:
            raise DeviceError("上传回读不一致")
    except ftplib.all_errors:
        raise DeviceError("存储卡上传失败") from None


def cache_file(pair, name, size, still_idle):
    if (
        not name.isprintable()
        or any(c in name for c in "/\\:")
        or len(name) > 240
        or not name.lower().endswith((".3mf", ".gcode", ".stl"))
        or not 0 < size <= 48 * 1024**2
    ):
        raise DeviceError("Unsupported cache entry")
    try:
        with closing(_CardReader(context=pair.tls, timeout=6)) as ftp:
            ftp.open_card(pair)
            ftp.cwd("/cache")
            ftp.voidcmd("TYPE I")
            ftp.approved_read = "RETR " + name
            buf = bytearray()
            end = time.monotonic() + 50
            with ftp.transfercmd(ftp.approved_read) as stream:
                while len(buf) <= size:
                    if time.monotonic() > end or not still_idle():
                        raise DeviceError("Sync interrupted")
                    chunk = stream.recv(65536)
                    if not chunk:
                        break
                    buf.extend(chunk)
            ftp.voidresp()
            if len(buf) != size:
                raise DeviceError("Size changed during sync")
            return bytes(buf)
    except ftplib.all_errors:
        raise DeviceError("Cache not available") from None
