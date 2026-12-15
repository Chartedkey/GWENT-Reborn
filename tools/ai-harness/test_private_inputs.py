"""Fixture tests for the private boundary. No client files or simulated reports."""
import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile

import private_inputs as inputs
import proof


class PrivateInputs(unittest.TestCase):
    def test_control_manifest(self):
        self.assertEqual(len(inputs.PRIVATE), 116)
        self.assertEqual(sum(name.startswith("client/") for name in inputs.PRIVATE), 115)
        self.assertEqual(inputs.PRIVATE["host/GwentAI.dll"], proof.REFERENCE["engine"]["ai_sha256"])
        self.assertEqual(inputs.SIZE, 37563465)

    def test_exact_names_sizes_and_digests_before_staging(self):
        files = [("a", b"first"), ("b", b"second")]
        expected = {n: hashlib.sha256(data).hexdigest() for n, data in files}

        def fixture(entries):
            stream = BytesIO()
            with warnings.catch_warnings(), ZipFile(stream, "w") as z:
                warnings.simplefilter("ignore", UserWarning)
                for name, data in entries:
                    z.writestr(name, data)
            return stream

        with patch.multiple(inputs, PRIVATE=expected, COUNT=2, SIZE=11), tempfile.TemporaryDirectory() as work:
            root = Path(work)
            self.assertEqual(inputs.validated(fixture(files)), dict(files))
            for entries in (files[:1], files + [("c", b"")], [files[0], ("a", b"second")],
                            [files[0], ("../b", b"second")], [files[0], ("b", b"differ")],
                            [files[0], ("b", b"short")]):
                with self.assertRaises(ValueError):
                    inputs.stage(fixture(entries), root)
                self.assertEqual(list(root.iterdir()), [])

    def test_reject_http_and_do_not_log_credentials(self):
        for url in ("http://private.invalid/package", "https://user:password@private.invalid/"):
            with patch.object(inputs, "build_opener") as opener:
                with self.assertRaises(RuntimeError) as failure:
                    inputs.receive(url, Path("."), "test-key")
                opener.assert_not_called()
                self.assertNotIn("test-key", str(failure.exception))
                self.assertNotIn(url, str(failure.exception))
        self.assertIsNone(inputs.NoRedirect().redirect_request(None, None, 302, "", {}, "http://other.invalid/"))

    def test_linux_reference_cannot_pass_as_windows(self):
        reference = proof.HERE.parents[1] / "docs/ai-performance/w11/linux"
        with self.assertRaisesRegex(ValueError, "Windows"):
            proof.check_windows_reports(reference)


if __name__ == "__main__":
    unittest.main()
