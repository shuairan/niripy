"""Socket tests against a real Unix socket server instead of mocks."""

import asyncio
import json
import socket
import threading

import pytest

from niripy.events import NiriEvent, TouchpadToggled
from niripy.instances import Instance
from niripy.models import CastKind
from niripy.sockets import Socket, SocketError


class FakeNiri:
    """Accepts connections one at a time and answers each with the next handler."""

    def __init__(self, path, *handlers):
        self.path = path
        self.requests = []
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(str(path))
        self._server.listen()
        self._thread = threading.Thread(target=self._run, args=(handlers,), daemon=True)
        self._thread.start()

    def _run(self, handlers):
        for handler in handlers:
            conn, _ = self._server.accept()
            with conn:
                self.requests.append(conn.recv(65536).decode())
                handler(conn)

    def close(self):
        self._thread.join(timeout=5)
        self._server.close()


class NiriStarter:
    """Starts fake niri servers and returns the client socket."""

    def __init__(self, path):
        self.path = path
        self.servers = []

    def __call__(self, *handlers):
        self.servers.append(FakeNiri(self.path, *handlers))
        return Socket(str(self.path))


@pytest.fixture
def niri(tmp_path):
    start = NiriStarter(tmp_path / "niri.sock")
    yield start
    for server in start.servers:
        server.close()


def reply(*chunks):
    """Send the chunks separately. The pause is what makes the client see a partial reply."""

    def handler(conn):
        for i, chunk in enumerate(chunks):
            if i:
                threading.Event().wait(0.05)
            conn.sendall(chunk)
        conn.recv(1)  # niri keeps the connection open until the client closes it

    return handler


def no_reply(conn):
    conn.recv(1)


def test_send_command_returns_reply(niri):
    sock = niri(reply(b'{"Ok":"Handled"}\n'))
    assert json.loads(sock.send_command({"Action": {"Quit": {}}})) == {"Ok": "Handled"}
    assert niri.servers[0].requests == ['{"Action": {"Quit": {}}}\n']


def test_send_command_reads_reply_sent_in_pieces(niri):
    data = '{"Ok":{"Version":"é"}}\n'.encode()
    split = data.index("é".encode()) + 1  # in the middle of a character
    sock = niri(reply(data[:split], data[split:]))
    assert json.loads(sock.send_command("Version")) == {"Ok": {"Version": "é"}}


def test_send_command_works_again_after_timeout(niri, monkeypatch):
    monkeypatch.setattr("niripy.sockets.COMMAND_TIMEOUT", 0.1)
    sock = niri(no_reply, reply(b'{"Ok":"Handled"}\n'))
    with pytest.raises(SocketError):
        sock.send_command("Version")
    assert json.loads(sock.send_command("Version")) == {"Ok": "Handled"}


def test_send_command_raises_when_niri_hangs_up(niri):
    sock = niri(lambda conn: None)
    with pytest.raises(SocketError):
        sock.send_command("Version")


def test_async_event_stream_handles_long_lines(niri):
    """WindowsChanged with many windows exceeds asyncio's default limit of 64 KiB."""
    line = json.dumps({"WindowsChanged": {"windows": ["x" * 200_000]}}) + "\n"
    sock = niri(lambda conn: conn.sendall(line.encode()))

    async def collect():
        return [received async for received in sock.async_event_stream()]

    assert asyncio.run(asyncio.wait_for(collect(), timeout=5)) == [line]


def test_touchpad_toggled_event():
    event = NiriEvent.from_json('{"TouchpadToggled":{"on":false}}')
    assert event == TouchpadToggled(on=False)


OUTPUT = {
    "name": "HEADLESS-1", "make": "x", "model": "x", "serial": None, "physical_size": None,
    "modes": [], "current_mode": None, "is_custom_mode": False, "vrr_supported": False,
    "vrr_enabled": False, "logical": None,
}
CAST = {
    "stream_id": 1, "session_id": 2, "kind": "ExtImageCopyCapture", "target": {"Output": {"name": "DP-1"}},
    "is_dynamic_target": False, "is_active": True, "pid": None, "pw_node_id": None,
}


def test_instance_requests(niri, monkeypatch):
    def ok(payload):
        return reply((json.dumps({"Ok": payload}) + "\n").encode())

    sock = niri(
        ok({"Version": "26.04"}),
        ok({"Outputs": {"a": OUTPUT, "b": {**OUTPUT, "max_bpc": 10}}}),
        ok({"Casts": [CAST]}),
    )
    monkeypatch.setenv("NIRI_SOCKET", str(sock.path))
    instance = Instance()
    outputs = instance.get_outputs()
    assert [(o.physical_size, o.max_bpc) for o in outputs] == [(None, None), (None, 10)]
    assert instance.get_casts()[0].kind is CastKind.EXT_IMAGE_COPY_CAPTURE
    assert niri.servers[0].requests == ['"Version"\n', '"Outputs"\n', '"Casts"\n']
