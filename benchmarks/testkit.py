"""Shared base for tests: any attempt to open a real connection fails."""
import socket
import unittest
from unittest import mock


class OfflineTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        for target in ("connect", "connect_ex"):
            patcher = mock.patch.object(socket.socket, target, side_effect=AssertionError("network used in a test"))
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("socket.getaddrinfo", side_effect=AssertionError("network used in a test"))
        patcher.start()
        self.addCleanup(patcher.stop)
