"""Fragmented TLS reads, bounded storage listings, and error masking."""

from io import BytesIO
from struct import pack, unpack
from types import SimpleNamespace as Obj
from unittest.mock import MagicMock

import pytest

from printdock.devices import DeviceError, media
from printdock.devices.stream import LiveCamera


def test_live_camera_shares_frames_and_closes(pair, monkeypatch):
    from threading import Event

    release = Event()
    started = []

    def frames(p):
        started.append(p)
        yield b"first"
        release.wait(3)
        yield b"last"

    monkeypatch.setattr(media, "frames", frames)
    live = LiveCamera()
    assert live.read(pair, live=False) is None
    first = live.read(pair)
    assert first[2] == b"first"
    assert live.read(pair) == live.read(pair, live=False) == first
    assert live.read(pair, after=first[0]) is None
    assert started == [pair]
    worker = live.worker
    live.stop()
    release.set()
    worker.join(2)
    assert not worker.is_alive()
    assert live.latest is None


def test_multi_frame_single_login(pair, tls):
    frames = [b"\xff\xd8\xff" + x + b"\xff\xd9" for x in (b"one", b"two")]
    tls.recv.side_effect = BytesIO(b"".join(pack("<IIII", len(j), 0, 0, 0) + j for j in frames)).read
    reader = media.frames(pair)
    assert [next(reader), next(reader)] == frames
    reader.close()
    tls.sendall.assert_called_once()


@pytest.fixture()
def pair():
    return Obj(ip="192.168.1.20", serial="demo", code="12345678", tls=MagicMock())


@pytest.fixture()
def tls(monkeypatch, pair):
    mock = MagicMock()
    monkeypatch.setattr(media.socket, "create_connection", mock)
    pair.raw = mock
    return pair.tls.wrap_socket.return_value.__enter__.return_value


@pytest.mark.parametrize("fragment", [1, 3, 16, 4096])
def test_camera_fragmentation(pair, tls, fragment):
    jpeg = b"\xff\xd8\xff\xe0demo\xff\xd9"
    stream = BytesIO(pack("<IIII", len(jpeg), 0, 1, 0) + jpeg + b"next")
    tls.recv.side_effect = lambda n: stream.read(min(n, fragment))
    assert media.camera(pair) == jpeg
    pair.raw.assert_called_once_with((pair.ip, 6000), timeout=4)
    assert pair.tls.wrap_socket.call_args.kwargs["server_hostname"] == pair.serial
    assert unpack("<IIII32s32s", tls.sendall.call_args.args[0]) == (
        64,
        0x3000,
        0,
        0,
        b"bblp".ljust(32, b"\0"),
        b"12345678".ljust(32, b"\0"),
    )
    assert stream.read() == b"next"


@pytest.mark.parametrize(
    "length,packet",
    [
        (0, b""),
        (1 << 28, b""),
        (20, b"short"),
        (6, b"badjpg"),
        (6, b"\xff\xd8\xffbad"),
    ],
)
def test_bad_camera_frame_is_rejected(pair, tls, length, packet):
    tls.recv.side_effect = BytesIO(pack("<IIII", length, 0, 1, 0) + packet).read
    with pytest.raises(DeviceError):
        media.camera(pair)


def test_camera_timeout_sanitized(pair, tls):
    tls.recv.side_effect = TimeoutError(pair.code)
    with pytest.raises(DeviceError) as error:
        media.camera(pair)
    assert pair.code not in str(error.value)


@pytest.mark.parametrize(
    "path",
    [
        None,
        "",
        "cache",
        "/../",
        "/a/./b",
        "/a\\b",
        "/a\x00",
        "/a\r\nDELE x",
        "/" + "a" * 512,
    ],
)
def test_invalid_paths_blocked_before_connection(pair, tls, path):
    with pytest.raises(DeviceError, match="folder"):
        media.files(pair, path)
    pair.raw.assert_not_called()


@pytest.mark.parametrize("path,expected", [("/", "/"), ("//cache/a/", "/cache/a"), ("/d e", "/d e")])
def test_normalize(path, expected):
    assert media.validate_folder(path) == expected


def test_ftps_requires_implicit_tls_and_protected_data(pair, tls, monkeypatch):
    ftp = media._CardReader(context=pair.tls)
    ftp.getresp = MagicMock()
    ftp.login = MagicMock()
    ftp.voidcmd = MagicMock()
    ftp.open_card(pair)
    ftp.login.assert_called_once_with("bblp", pair.code)
    assert [c.args[0] for c in ftp.voidcmd.call_args_list] == ["PBSZ 0", "PROT P"]
    assert pair.tls.wrap_socket.call_args.kwargs["server_hostname"] == pair.serial
    data = MagicMock()
    transfer = MagicMock(return_value=(data, 100))
    monkeypatch.setattr(media.ftplib.FTP, "ntransfercmd", transfer)
    _, size = ftp.ntransfercmd("LIST")
    assert size == 100
    pair.tls.wrap_socket.assert_called_with(data, server_hostname=pair.serial, session=ftp.sock.session)
    with pytest.raises(DeviceError):
        ftp.ntransfercmd("RETR file")
    ftp._prot_p = False
    with pytest.raises(DeviceError):
        ftp.ntransfercmd("LIST")
    transfer.assert_called_once()


def _listing(pair, payload):
    ftp = media._CardReader(context=pair.tls)
    ftp.voidcmd = MagicMock()
    ftp.voidresp = MagicMock()
    ftp.transfercmd = MagicMock()
    ftp.transfercmd.return_value.__enter__.return_value.makefile.return_value = BytesIO(payload)
    return ftp.entries()


def test_listing_preserves_spaces_skips_links_and_special_paths(pair):
    rows = (
        b"drwxr-xr-x 1 root root 0 Dec 10 2024 cache\r\n"
        b"-rw-r--r-- 1 root root 235 Dec 10 13:00 test part.gcode.3mf\r\n"
        b"lrwxr-xr-x 1 root root 12 Dec 10 2024 symlink\r\n"
        b"drwxr-xr-x 1 root root 0 Dec 10 2024 ..\r\n"
        b"drwxr-xr-x 1 root root 0 Dec 10 2024 ../malformed\r\n"
    )
    assert _listing(pair, rows) == [
        {"name": "cache", "directory": True, "size": None, "modified": "Dec 10 2024"},
        {
            "name": "test part.gcode.3mf",
            "directory": False,
            "size": 235,
            "modified": "Dec 10 13:00",
        },
    ]


@pytest.mark.parametrize("payload", [b"A" * 2050, b"x\n" * 4097])
def test_listing_limits(pair, payload):
    with pytest.raises(DeviceError):
        _listing(pair, payload)


def test_ftps_failure_masked(pair, tls):
    pair.raw.side_effect = OSError(pair.code)
    with pytest.raises(DeviceError) as err:
        media.files(pair, "/cache")
    assert pair.code not in str(err.value)
