"""Row 1782 (step 6 of 1535, AP1 and AP2): a new port or a new container with the same data folder keeps the preferences.

Run: python3 -m unittest test_preferences_ports_1535 (from tests/). Starts the real launcher as a process; reads docker/compose.yaml as text (no Docker needed).
"""
import json
import re
import unittest

from _paths import ROOT

import test_preferences_1535 as base


class Step6Ports1535(base.Folder1769):
    """Row 1782 (step 6): the launcher start and the container start keep the preferences because they live in the data folder."""

    def test_three_starts_on_three_ports_keep_the_preferences(self):
        """AP1: the real launcher started 3 times on 3 different ports against ONE data folder gives the page the same preferences each time (3 starts, 3 ports, 1 value set).
        There is no desktop shell in this tree; the launcher with --data and a port is what is run here."""
        from test_main import Process, free_port, get, port_of
        self.assertEqual(self.prefs.save({"set": base.CHOICES})[0], 200)
        before = self.disk()
        seen, ports = [], []
        for _ in range(3):
            port = free_port()
            p = Process("--data", str(self.dir), "--port", str(port), home=self.dir)
            self.addCleanup(p.close)
            self.assertEqual(port_of(p.address_line()), port)
            status, html = get(port, "/")
            self.assertEqual(status, 200)
            m = re.search(r'<script type="application/json" id="clark-prefs">(.*?)</script>', html)
            seen.append(json.loads(m.group(1))["values"])
            ports.append(port)
            self.assertEqual(p.stop(), 0)
        self.assertEqual(len(set(ports)), 3)
        self.assertEqual(seen, [base.CHOICES] * 3)
        self.assertEqual(self.disk(), before)               # three starts changed nothing in the file

    def test_compose_mounts_data_and_starts_with_data(self):
        """AP2: compose.yaml mounts the host data folder read-write at /data and starts clark with --data /data, so a new container with the same folder reads the same preferences.json (1 mount, 1 start line)."""
        text = (ROOT / "docker" / "compose.yaml").read_text(encoding="utf-8")
        self.assertRegex(text, r"- type: bind\n\s+source: \$\{CLARK_DATA_DIR:-\$\{HOME\}/Library/Application Support/clark\}\n\s+target: /data\n")
        mount = text.split("target: /data", 1)[1].split("\n", 3)[1:3]
        self.assertNotIn("read_only", " ".join(mount))
        self.assertEqual(len(re.findall(r"exec python3 -m clark --data /data --port 8766", text)), 1)
        self.assertEqual(len(re.findall(r"check-data --data /data", text)), 1)
        self.assertNotRegex(text, r"(?m)^\s*(?:-\s+)?/data\b")     # no anonymous or named volume at /data: only the bind above
        self.assertNotRegex(text, r"(?m)^volumes:")
        # the file a new container reads is the data folder's own file, found by name only
        self.prefs.save({"set": base.CHOICES})
        self.assertEqual(base.preference_file.Preferences(self.dir).values()["values"], base.CHOICES)


    def test_a_taken_port_moves_and_keeps_the_preferences(self):
        """AP1 (case 2): the launcher on a taken port starts nothing and changes nothing (exit 1, the port-taken words, the file as it was); it offers no automatic move,
        so the start on the free port next to it (free_port_near) is a new port and gives the same preferences (1 refusal, 1 start)."""
        import socket
        from clark import __main__ as launcher
        from clark import server
        from test_main import Process, get, port_of
        self.assertEqual(self.prefs.save({"set": base.CHOICES})[0], 200)
        before = self.disk()
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            taken = busy.getsockname()[1]
            p = Process("--data", str(self.dir), "--port", str(taken), home=self.dir)
            self.addCleanup(p.close)
            code, out, err = p.finish()
            self.assertEqual((code, out, err), (1, [], [server.PORT_TAKEN]))
            self.assertEqual(self.disk(), before)
            other = launcher.free_port_near(taken)
        self.assertIsNotNone(other)
        self.assertNotEqual(other, taken)
        q = Process("--data", str(self.dir), "--port", str(other), home=self.dir)
        self.addCleanup(q.close)
        self.assertEqual(port_of(q.address_line()), other)
        status, html = get(other, "/")
        self.assertEqual(status, 200)
        got = json.loads(re.search(r'<script type="application/json" id="clark-prefs">(.*?)</script>', html).group(1))
        self.assertEqual(got["values"], base.CHOICES)
        self.assertEqual(q.stop(), 0)
        self.assertEqual(self.disk(), before)

    def test_compose_keeps_the_port_setting(self):
        """AP1 (case 4): compose.yaml publishes CLARK_PORT (default 8766) on 127.0.0.1 only, to the fixed port 8766 inside, (1 published line)."""
        text = (ROOT / "docker" / "compose.yaml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'- "127\.0\.0\.1:\$\{CLARK_PORT:-8766\}:8766"', text), ['- "127.0.0.1:${CLARK_PORT:-8766}:8766"'])
        self.assertIn('CLARK_PORT: "8766"', text)                                     # the port inside the container stays 8766
        self.assertIn('CLARK_PUBLISHED_PORT: "${CLARK_PORT:-8766}"', text)

    def test_an_empty_data_folder_starts_clean(self):
        """AP1 (case 5): the launcher on an empty data folder starts (exit 0 on Ctrl+C, no error line) and the page is given no preferences and offers the browser's own for import (0 values)."""
        from test_main import Process, free_port, get, port_of
        self.assertEqual(self.disk(), None)
        port = free_port()
        p = Process("--data", str(self.dir), "--port", str(port), home=self.dir)
        self.addCleanup(p.close)
        self.assertEqual(port_of(p.address_line()), port)
        status, html = get(port, "/")
        self.assertEqual(status, 200)
        got = json.loads(re.search(r'<script type="application/json" id="clark-prefs">(.*?)</script>', html).group(1))
        self.assertEqual(got["values"], {})
        self.assertEqual(p.stop(), 0)
        self.assertEqual(p.errors, [])


if __name__ == "__main__":
    unittest.main()
