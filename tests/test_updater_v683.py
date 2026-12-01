# -*- coding: utf-8 -*-
"""v6.83 — أمان المحدّث: سقف الحجم، رفض المسارات الخارجة، وتحقّق التوقيع."""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import update_signing
import updater

SHA = "b" * 40
SEED = bytes(range(32))


def fresh_db():
    d = tempfile.mkdtemp(prefix="upd683_")
    return database.DB(path=os.path.join(d, "t.db"))


def make_zip(files, sha=SHA, manifest=None):
    buf = io.BytesIO()
    root = "Pharmacy-App-%s/" % sha
    with zipfile.ZipFile(buf, "w") as zf:
        for rel, content in files.items():
            zf.writestr(root + rel, content)
        if manifest is not None:
            zf.writestr(root + updater.MANIFEST_NAME,
                        json.dumps(manifest, ensure_ascii=False))
    return buf.getvalue()


def signed_manifest(files, sha=SHA, seed=SEED):
    m = {"sha": sha,
         "files": {rel: hashlib.sha256(c.encode("utf-8")).hexdigest()
                   for rel, c in files.items()}}
    payload = updater._manifest_payload(m)
    m["signature"] = update_signing.sign(seed, payload).hex()
    return m


class Base(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()
        self.base = tempfile.mkdtemp(prefix="upd683_app_")
        self.zip_bytes = b""
        self._real_bytes = updater._http_bytes
        updater._http_bytes = lambda url, **kw: self.zip_bytes
        self._key = updater.UPDATE_PUBKEY_HEX
        self.addCleanup(self._clean)

    def _clean(self):
        updater._http_bytes = self._real_bytes
        updater.UPDATE_PUBKEY_HEX = self._key
        self.db.close()
        shutil.rmtree(self.base, ignore_errors=True)

    def write_local(self, rel, content):
        path = os.path.join(self.base, *rel.split("/"))
        os.makedirs(os.path.dirname(path) or self.base, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)


class SizeCapTests(Base):
    def test_oversize_header_is_refused_before_downloading(self):
        calls = {"n": 0}

        class R:
            headers = {"Content-Length": str(updater.MAX_UPDATE_BYTES + 1)}

            def read1(self, n):
                calls["n"] += 1
                return b""

            def read(self, n=-1):
                return b""

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        orig = updater.urllib.request.urlopen
        updater.urllib.request.urlopen = lambda *a, **k: R()
        try:
            with self.assertRaises(updater.UpdateError) as ctx:
                self._real_bytes("http://x/y.zip", max_bytes=updater.MAX_UPDATE_BYTES)
        finally:
            updater.urllib.request.urlopen = orig
        self.assertIn("أكبر من المسموح", str(ctx.exception))
        self.assertEqual(calls["n"], 0, "نزّل بايتات قبل ما يرفض")

    def test_oversize_body_is_cut_off(self):
        class R:
            headers = {}

            def read1(self, n):
                return b"x" * (1024 * 1024)

            def read(self, n=-1):
                return b""

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        orig = updater.urllib.request.urlopen
        updater.urllib.request.urlopen = lambda *a, **k: R()
        try:
            with self.assertRaises(updater.UpdateError):
                self._real_bytes("http://x/y.zip", max_bytes=1024 * 1024)
        finally:
            updater.urllib.request.urlopen = orig


class ZipSafetyTests(Base):
    def test_parent_escape_is_refused_and_nothing_is_written(self):
        self.zip_bytes = make_zip({"main.py": "X", "../evil.txt": "PWNED"})
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.apply_update(self.db, self.base, SHA)
        self.assertIn("غير آمن", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.base), "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.base, "evil.txt")))

    def test_absolute_path_is_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("Pharmacy-App-%s/main.py" % SHA, "X")
            zf.writestr("/etc/passwd", "PWNED")
        self.zip_bytes = buf.getvalue()
        with self.assertRaises(updater.UpdateError):
            updater.apply_update(self.db, self.base, SHA)

    def test_symlink_entry_is_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("Pharmacy-App-%s/main.py" % SHA, "X")
            info = zipfile.ZipInfo("Pharmacy-App-%s/link.py" % SHA)
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, "/etc/passwd")
        self.zip_bytes = buf.getvalue()
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.apply_update(self.db, self.base, SHA)
        self.assertIn("رابط رمزي", str(ctx.exception))


class SignatureTests(Base):
    def _files(self):
        return {"main.py": "NEW CODE", "helper.py": "HELPER"}

    def test_absent_manifest_installs_with_a_warning(self):
        self.zip_bytes = make_zip(self._files())
        updated, _rb = updater.apply_update(self.db, self.base, SHA)
        self.assertGreaterEqual(updated, 2)
        self.assertEqual(self.db.get_setting(updater.K_SIGN_STATE), "absent")
        self.assertIn("مش موقّع", self.db.get_setting(updater.K_SIGN_NOTE))

    def test_unsigned_manifest_installs_with_a_warning(self):
        m = {"sha": SHA, "files": {}}
        self.zip_bytes = make_zip(self._files(), manifest=m)
        updater.apply_update(self.db, self.base, SHA)
        self.assertEqual(self.db.get_setting(updater.K_SIGN_STATE), "unsigned")

    def test_signature_without_an_embedded_key_does_not_block(self):
        files = self._files()
        self.zip_bytes = make_zip(files, manifest=signed_manifest(files))
        updater.UPDATE_PUBKEY_HEX = ""
        updater.apply_update(self.db, self.base, SHA)
        self.assertEqual(self.db.get_setting(updater.K_SIGN_STATE), "nokey")

    def test_good_signature_is_accepted(self):
        files = self._files()
        updater.UPDATE_PUBKEY_HEX = update_signing.public_key(SEED).hex()
        self.zip_bytes = make_zip(files, manifest=signed_manifest(files))
        updater.apply_update(self.db, self.base, SHA)
        self.assertEqual(self.db.get_setting(updater.K_SIGN_STATE), "signed")
        self.assertEqual(self.db.get_setting(updater.K_SIGN_NOTE), "")
        with open(os.path.join(self.base, "main.py"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "NEW CODE")

    def test_wrong_signature_fails_loudly(self):
        files = self._files()
        updater.UPDATE_PUBKEY_HEX = update_signing.public_key(SEED).hex()
        m = signed_manifest(files, seed=bytes(range(1, 33)))
        self.zip_bytes = make_zip(files, manifest=m)
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.apply_update(self.db, self.base, SHA)
        self.assertIn("توقيع", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(self.base, "main.py")))

    def test_changed_file_fails_the_hash_check(self):
        files = self._files()
        updater.UPDATE_PUBKEY_HEX = update_signing.public_key(SEED).hex()
        manifest = signed_manifest(files)
        tampered = dict(files)
        tampered["main.py"] = "EVIL CODE"
        self.zip_bytes = make_zip(tampered, manifest=manifest)
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.apply_update(self.db, self.base, SHA)
        self.assertIn("مش مطابق", str(ctx.exception))
        self.assertFalse(os.path.exists(os.path.join(self.base, "main.py")))

    def test_manifest_for_another_revision_is_refused(self):
        files = self._files()
        updater.UPDATE_PUBKEY_HEX = update_signing.public_key(SEED).hex()
        self.zip_bytes = make_zip(files, manifest=signed_manifest(files, sha="c" * 40))
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.apply_update(self.db, self.base, SHA)
        self.assertIn("إصدار تاني", str(ctx.exception))


class SignToolTests(unittest.TestCase):
    """أداة التوقيع اللي بتشتغل على جهاز صاحب الصيدلية."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "sign_update_tool",
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "tools", "sign_update.py"))
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)

    def test_a_signed_manifest_verifies_and_tampering_fails(self):
        d = tempfile.mkdtemp(prefix="signtool_")
        with open(os.path.join(d, "main.py"), "w", encoding="utf-8") as f:
            f.write("x = 1\n")
        seed = bytes(range(32))
        key = os.path.join(d, "private.key")
        with open(key, "wb") as f:
            f.write(seed)
        self.assertEqual(self.tool.cmd_sign(d, key_path=key, sha="a" * 40), 0)
        with open(os.path.join(d, "update_manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        pub = update_signing.public_key(seed)
        self.assertTrue(update_signing.verify(
            pub, updater._manifest_payload(manifest),
            bytes.fromhex(manifest["signature"])))
        manifest["files"]["main.py"] = "0" * 64
        self.assertFalse(update_signing.verify(
            pub, updater._manifest_payload(manifest),
            bytes.fromhex(manifest["signature"])))

    def test_the_manifest_skips_data_and_logs(self):
        d = tempfile.mkdtemp(prefix="signtool2_")
        for name in ("main.py", "pharmacy.db", "error.log"):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write("x")
        files = [rel for _full, rel in self.tool._iter_files(d)]
        self.assertIn("main.py", files)
        self.assertNotIn("pharmacy.db", files)
        self.assertNotIn("error.log", files)


if __name__ == "__main__":
    unittest.main(verbosity=2)
