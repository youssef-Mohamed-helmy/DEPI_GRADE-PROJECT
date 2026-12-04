import json
import socket

import pytest

from tools.python_listener.main import ListenerError, listen, validate_options


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_validate_options_rejects_invalid_bounds():
    with pytest.raises(ListenerError):
        validate_options(80, "tcp", 1)
    with pytest.raises(ListenerError):
        validate_options(5000, "icmp", 1)
    with pytest.raises(ListenerError):
        validate_options(5000, "udp", 0)


def test_listener_binds_loopback_and_writes_json(tmp_path):
    output = listen(_free_port(), "tcp", 0.1, tmp_path)
    data = json.loads(output.read_text(encoding="utf-8"))
    assert data["bind_address"] == "127.0.0.1"
    assert data["protocol"] == "tcp"
    assert data["events"] == []
