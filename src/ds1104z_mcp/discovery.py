"""LAN discovery for instruments listening on the SCPI raw socket."""

from __future__ import annotations

import ipaddress
import socket
import struct
from concurrent.futures import ThreadPoolExecutor

from .errors import ValidationError

DEFAULT_PORT = 5555
VXI11_PORT = 111
MAX_HOSTS = 4096  # /20; a /16 scan would create 65k sockets and take minutes


def local_subnet() -> str:
    """Best-effort /24 of the primary LAN interface, without sending packets."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("8.8.8.8", 80))
        address = probe.getsockname()[0]
    except OSError:
        address = "192.168.1.1"
    finally:
        probe.close()
    return str(ipaddress.ip_network(address + "/24", strict=False))


def normalize_subnet(subnet: str | None) -> ipaddress.IPv4Network:
    if subnet is None:
        return ipaddress.ip_network(local_subnet(), strict=False)
    text = subnet.strip()
    if "/" not in text:
        if text.endswith("."):
            text += "0/24"
        elif text.count(".") == 2:
            text += ".0/24"
        else:
            text += "/24"
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError as exc:
        raise ValidationError(f"非法网段: {subnet!r} ({exc})") from exc
    if network.version != 4:
        raise ValidationError("只支持 IPv4 网段")
    if network.num_addresses > MAX_HOSTS + 2:
        raise ValidationError(
            f"扫描范围过大（{network.num_addresses} 个地址）；"
            f"最多扫描 /20（约 {MAX_HOSTS} 台主机）"
        )
    return network


def _port_open(host: str, port: int, timeout: float) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(float(timeout))
    try:
        return sock.connect_ex((host, int(port))) == 0
    except OSError:
        return False
    finally:
        sock.close()


def probe_host(
    host: str,
    port: int = DEFAULT_PORT,
    timeout: float = 0.25,
    idn_timeout: float = 1.0,
    *,
    probe_vxi11: bool = True,
) -> dict | None:
    result: dict | None = None
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(float(timeout))
    try:
        if sock.connect_ex((host, int(port))) == 0:
            sock.settimeout(float(idn_timeout))
            try:
                sock.sendall(b"*IDN?\n")
                data = bytearray()
                while b"\n" not in data and len(data) < 4096:
                    chunk = sock.recv(1024)
                    if not chunk:
                        break
                    data += chunk
                idn = (
                    bytes(data)
                    .split(b"\n", 1)[0]
                    .decode("ascii", "replace")
                    .strip()
                )
            except OSError:
                # Port is open but the raw-socket SCPI service may be wedged.
                # Report the host anyway; scope_connect can use VXI-11.
                result = {"host": host, "port": int(port), "idn": None, "idn_ok": False}
            else:
                result = {
                    "host": host,
                    "port": int(port),
                    "idn": idn or None,
                    "idn_ok": bool(idn),
                }
    except OSError:
        result = None
    finally:
        # A probe may have sent *IDN? and then timed out.  Close with RST
        # (SO_LINGER=0), matching the main transport: a graceful FIN can leave
        # the DS1000Z raw-socket SCPI service half-open and wedged.
        try:
            sock.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_LINGER,
                struct.pack("ii", 1, 0),
            )
        except OSError:
            pass
        sock.close()

    vxi11 = _port_open(host, VXI11_PORT, float(timeout)) if probe_vxi11 else False
    if result is None:
        if not vxi11:
            return None
        return {
            "host": host,
            "port": int(port),
            "idn": None,
            "idn_ok": False,
            "vxi11": True,
            "vxi11_port": VXI11_PORT,
            "transport": "vxi11",
        }
    result["vxi11"] = vxi11
    result["vxi11_port"] = VXI11_PORT if vxi11 else None
    return result


def discover(
    subnet: str | None = None,
    *,
    port: int = DEFAULT_PORT,
    timeout: float = 0.25,
    idn_timeout: float = 1.0,
    workers: int = 128,
    probe_vxi11: bool = True,
) -> dict:
    """Scan a CIDR (default: the primary /24) for SCPI devices."""
    network = normalize_subnet(subnet)
    if not 1 <= int(port) <= 65535:
        raise ValidationError("port 必须在 1..65535")
    if not 0.01 <= float(timeout) <= 10.0:
        raise ValidationError("timeout 必须在 0.01..10 秒")
    if not 0.05 <= float(idn_timeout) <= 10.0:
        raise ValidationError("idn_timeout 必须在 0.05..10 秒")
    hosts = [str(address) for address in network.hosts()]
    found: list[dict] = []
    with ThreadPoolExecutor(max_workers=min(max(1, int(workers)), max(1, len(hosts)))) as pool:
        futures = [
            pool.submit(
                probe_host,
                host,
                int(port),
                float(timeout),
                float(idn_timeout),
                probe_vxi11=bool(probe_vxi11),
            )
            for host in hosts
        ]
        for future in futures:
            result = future.result()
            if result:
                found.append(result)
    found.sort(key=lambda item: tuple(int(part) for part in item["host"].split(".")))
    return {
        "network": str(network),
        "port": int(port),
        "probe_vxi11": bool(probe_vxi11),
        "devices": found,
    }
