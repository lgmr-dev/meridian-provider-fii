import ipaddress
import socket

_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo


class NetworkBlocked(OSError):
    pass


def _is_loopback(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _check(sock: socket.socket, address: object) -> None:
    if sock.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address[0]):
        raise NetworkBlocked(f"the test network guard blocks a connection to {address[0]!r}")


def _connect(self: socket.socket, address: object) -> None:
    _check(self, address)
    return _real_connect(self, address)


def _connect_ex(self: socket.socket, address: object) -> int:
    _check(self, address)
    return _real_connect_ex(self, address)


def _getaddrinfo(host, *args, **kwargs):
    if host is not None and not _is_loopback(host):
        raise NetworkBlocked(f"the test network guard blocks a lookup of {host!r}")
    return _real_getaddrinfo(host, *args, **kwargs)


def install(patch=None) -> None:
    targets = ((socket.socket, "connect", _connect), (socket.socket, "connect_ex", _connect_ex))
    for owner, name, value in (*targets, (socket, "getaddrinfo", _getaddrinfo)):
        if patch is None:
            setattr(owner, name, value)
        else:
            patch.setattr(owner, name, value)
