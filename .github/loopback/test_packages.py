import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from client_config import ADAPTERS, ROOT, load_client
from packages import LOCK, check_archive, check_lock, extract_binary, fetch
from probe import check_network


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)

    def test_catalog(self):
        self.assertEqual(
            {p.stem for p in (ROOT / "clients").glob("*.json")}, set(ADAPTERS)
        )
        for name in ADAPTERS:
            self.assertEqual(load_client(name).adapter, name)
        check_lock(load_client("openai"))

    def test_reject_untrusted_settings(self):
        path = self.directory / "codex.json"
        text = (ROOT / "clients" / path.name).read_text()
        cfg = json.loads(text)
        for field, value in [
            ("command", "other"),
            ("adapter", "claude"),
            ("platform", "linux/arm64"),
            ("mode", "interactive"),
            ("version", "latest"),
            ("timeout_seconds", True),
            ("timeout_seconds", 46),
            ("timeout_seconds", 0),
            ("paths", []),
            ("paths", ["/other"]),
            ("digest", "sha512:00"),
            ("source", cfg["source"] + "?other"),
        ]:
            with self.subTest(field=field, value=value):
                path.write_text(json.dumps({**cfg, field: value}))
                with self.assertRaises(ValueError):
                    load_client("codex", self.directory)
        path.write_text('{"adapter":"codex",' + text[1:])
        with self.assertRaises(ValueError):
            load_client("codex", self.directory)
        with self.assertRaises(ValueError):
            load_client("../codex", self.directory)

    def test_integrity(self):
        data = self.directory / "input"
        data.write_bytes(b"wrong package")
        with self.assertRaises(ValueError):
            check_archive(data, load_client("claude"))
        lock = LOCK.read_text()
        for content in (
            lock + "-r other.txt",
            lock + lock,
            lock.replace("openai==", "other=="),
        ):
            data.write_text(content)
            with self.assertRaises(ValueError):
                check_lock(load_client("openai"), data)

    @patch("packages.subprocess.run")
    def test_download_checks_the_actual_file(self, run):
        client = load_client("codex")
        directory = self.directory / "download"

        def download(args, check):
            self.assertTrue(check)
            self.assertEqual(args[-1], client.source)
            self.assertEqual(
                args[args.index("--output") + 1], directory / "package.tgz"
            )
            (directory / "package.tgz").write_bytes(b"unexpected content")

        run.side_effect = download
        with self.assertRaisesRegex(ValueError, "integrity"):
            fetch(client, directory)

    @patch("packages.subprocess.run")
    def test_wheel_failure_classification(self, run):
        for i, (message, error) in enumerate(
            [
                (b"DO NOT MATCH THE HASHES. Connection aborted", ValueError),
                (b"private-marker", ValueError),
                (b"Connection timed out", subprocess.CalledProcessError),
            ]
        ):
            run.return_value = subprocess.CompletedProcess(["pip"], 1, stderr=message)
            with self.assertRaises(error) as failure:
                fetch(load_client("openai"), self.directory / str(i))
            self.assertNotIn("private-marker", str(failure.exception))

    def test_binary_selection(self):
        for i, entries in enumerate(
            [[], ["other"], ["codex", "codex"], ["codex"], ["link"]]
        ):
            path = self.directory / "package.tgz"
            output = self.directory / str(i)
            with tarfile.open(path, "w:gz") as tar:
                for name in entries:
                    info = tarfile.TarInfo("package/" + name)
                    if name == "link":
                        info.name = "package/codex"
                        info.type = tarfile.SYMTYPE
                        info.linkname = "other"
                    else:
                        info.size = 3
                    tar.addfile(info, io.BytesIO(b"bin"))
            if entries == ["codex"]:
                extract_binary(path, "codex", output)
                self.assertEqual(output.read_bytes(), b"bin")
            else:
                with self.assertRaises(ValueError):
                    extract_binary(path, "codex", output)

    @patch("probe.socket.if_nameindex")
    @patch("probe.Path.read_text", autospec=True)
    def test_network_guard(self, read, interfaces):
        for names, active, allowed in [
            (["lo"], ["lo"], True),
            (["lo", "tunl0"], ["lo"], True),
            (["lo", "tunl0"], ["lo", "tunl0"], False),
            (["lo", "eth0"], ["lo"], False),
            (["lo"], [], False),
            ([], [], False),
        ]:
            with self.subTest(names=names, active=active):
                interfaces.return_value = list(enumerate(names))
                read.side_effect = lambda path, up=active: (
                    "0x1" if path.parent.name in up else "0x0"
                )
                if allowed:
                    check_network()
                else:
                    with self.assertRaises(SystemExit):
                        check_network()
