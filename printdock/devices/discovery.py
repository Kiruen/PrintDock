"""Bambu LAN discovery for already paired devices only."""

import logging
import select
import socket
import time
from contextlib import ExitStack
from ipaddress import ip_address, ip_network
from pathlib import Path

GROUP = "239.255.255.250"
SEARCH = (
    b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1990\r\n"
    b'ST: urn:bambulab-com:device:3dprinter:1\r\nMAN: "ssdp:discover"\r\nMX: 3\r\n\r\n'
)


def mac_for(ip):
    try:
        for line in Path("/proc/net/arp").read_text().splitlines()[1:]:
            row = line.split()
            if len(row) == 6 and row[0] == ip and int(row[2], 16) & 2:
                return row[3].upper()
    except (OSError, ValueError):
        pass
    return None


def candidate(data, sender, pair):
    if sender == pair.ip or ip_address(sender) not in ip_network(pair.ip + "/24", strict=False):
        return False
    headers = {}
    for line in data.splitlines():
        name, _, value = line.partition(b":")
        headers[name.lower()] = value.strip()
    return (
        headers.get(b"usn") == pair.serial.encode()
        and headers.get(b"location") == sender.encode()
        and b"bambulab" in data.lower()
    )


def discover(interface, stop):
    with ExitStack() as stack:
        sockets = []
        for port in (1990, 2021):
            s = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("", port))
                local = socket.inet_aton(interface)
                s.setsockopt(
                    socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + local
                )
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, local)
                s.sendto(SEARCH, (GROUP, 1990))
                sockets.append(s)
            except OSError:
                logging.warning("Printer discovery unavailable on UDP %d", port)
        end = time.monotonic() + 5
        while sockets and time.monotonic() < end and not stop.is_set():
            for sock in select.select(sockets, [], [], 0.5)[0]:
                data, (sender, _) = sock.recvfrom(4096)
                yield data, sender


def recover(fleet):
    pending = {}
    for key, p in fleet.printers.items():
        pair = p.port.offline_pair()
        if pair and ip_address(pair.ip).version == 4:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
                route.connect((pair.ip, 1990))
                interface = route.getsockname()[0]
            pending.setdefault(interface, {})[key] = pair
    for interface, devices in pending.items():
        seen = set()
        for data, ip in discover(interface, fleet.stop_signal):
            for key, pair in list(devices.items()):
                if (key, ip) in seen or not candidate(data, ip, pair):
                    continue
                seen.add((key, ip))
                try:
                    with (
                        socket.create_connection((ip, 8883), timeout=3) as raw,
                        pair.tls.wrap_socket(raw, server_hostname=pair.serial),
                    ):
                        pass
                except OSError:
                    continue
                if not fleet.stop_signal.is_set() and fleet.get(key).port.relocate(pair, ip):
                    del devices[key]
                    fleet.store.add_event(
                        key, "ip_changed", "info", f"设备证书已验证，地址变更 {pair.ip} → {ip}"
                    )
            if not devices:
                break


def watch(fleet):
    while not fleet.stop_signal.wait(2):
        try:
            recover(fleet)
        except Exception as exc:
            logging.warning("Printer discovery: %s", type(exc).__name__)
        if fleet.stop_signal.wait(23):
            break
