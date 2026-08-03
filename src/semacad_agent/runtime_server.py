from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path
import socket

from semacad_core.ipc import receive_frame, response_error, response_ok, send_frame, validate_request

from .keychain import MacKeychainStore
from .runtime import AgentRuntimeService


def read_session_key(fd: int) -> str:
    raw = os.read(fd, 64)
    os.close(fd)
    if len(raw) != 32:
        raise RuntimeError("session secret pipe must contain exactly 32 bytes")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def parent_process_is_alive(expected_pid: int) -> bool:
    return expected_pid > 1 and os.getppid() == expected_pid


def serve(
    socket_path: Path,
    session_key: str,
    service: AgentRuntimeService,
    *,
    parent_pid: int,
) -> None:
    socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(socket_path.parent, 0o700)
    if socket_path.exists():
        raise RuntimeError("refusing to replace existing Agent Runtime socket")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(str(socket_path))
        os.chmod(socket_path, 0o600)
        server.listen(4)
        server.settimeout(1.0)
        while True:
            if not parent_process_is_alive(parent_pid):
                return
            try:
                connection, _ = server.accept()
            except socket.timeout:
                continue
            with connection:
                request_id = "unknown"
                try:
                    raw = receive_frame(connection)
                    request_id = str(raw.get("requestId", "unknown"))
                    request = validate_request(raw, session_key)
                    result = service.dispatch(request["method"], request["params"])
                except Exception as error:
                    response = response_error(request_id, error)
                else:
                    response = response_ok(request["requestId"], result)
                try:
                    send_frame(connection, response)
                except (BrokenPipeError, ConnectionResetError, EOFError, OSError):
                    # The UI owns the request deadline and may close the socket
                    # while a provider call is still unwinding. A disconnected
                    # caller must not terminate the signed long-lived helper.
                    continue
    finally:
        server.close()
        try:
            socket_path.unlink()
        except FileNotFoundError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--secret-fd", required=True, type=int)
    parser.add_argument("--parent-pid", required=True, type=int)
    arguments = parser.parse_args()
    session_key = read_session_key(arguments.secret_fd)
    serve(
        arguments.socket,
        session_key,
        AgentRuntimeService(MacKeychainStore()),
        parent_pid=arguments.parent_pid,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
