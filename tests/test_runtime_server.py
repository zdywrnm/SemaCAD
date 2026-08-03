from __future__ import annotations

import unittest
from unittest import mock
from pathlib import Path
import tempfile

from semacad_agent.runtime_server import parent_process_is_alive, serve


class RuntimeServerLifecycleTests(unittest.TestCase):
    def test_parent_process_identity_must_still_match(self) -> None:
        with mock.patch("semacad_agent.runtime_server.os.getppid", return_value=4200):
            self.assertTrue(parent_process_is_alive(4200))
            self.assertFalse(parent_process_is_alive(4201))
            self.assertFalse(parent_process_is_alive(1))

    def test_server_removes_socket_when_parent_is_already_gone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            socket_path = Path(directory) / "agent.sock"
            with mock.patch("semacad_agent.runtime_server.os.getppid", return_value=4200):
                serve(socket_path, "session-key", object(), parent_pid=4201)
            self.assertFalse(socket_path.exists())


if __name__ == "__main__":
    unittest.main()
