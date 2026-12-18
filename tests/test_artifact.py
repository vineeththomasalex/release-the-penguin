import copy
import hashlib
import importlib.util
import json
import pathlib
import struct
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("verify", ROOT / "tools" / "verify.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class ArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assets = ROOT / "site" / "assets"
        cls.original = (assets / "release-the-penguin.exe").read_bytes()
        cls.linux = (assets / "penguin-linux").read_bytes()
        cls.manifest = json.loads((assets / "manifest.json").read_text())

    def adjusted(self, data):
        manifest = copy.deepcopy(self.manifest)
        manifest["originalSize"] = len(data)
        manifest["originalSha256"] = hashlib.sha256(data).hexdigest()
        return manifest

    def test_exact_extraction_and_native_protections(self):
        self.assertEqual(verify.extract(self.original, self.manifest), self.linux)
        self.assertLessEqual(len(self.original), 4096)
        self.assertTrue(verify.pe(self.original)["aslr"])
        self.assertTrue(verify.elf(self.linux)["relro"])

    def test_both_loaders_reach_one_copy_after_the_cut(self):
        result = verify.shared(self.original, self.manifest, verify.pe(self.original), verify.elf(self.linux))
        self.assertEqual(result["peOffset"] - result["elfOffset"], self.manifest["cutOffset"])
        self.assertEqual(result["colorChanges"], {"linux": 5, "windows": 6})
        self.assertEqual(result["drawingBytes"], 75)
        with self.assertRaises(ValueError):
            verify.pe(self.original[:self.manifest["cutOffset"]])

    def test_cannot_skip_a_color_change_at_the_overlay_boundary(self):
        altered = bytearray(self.original)
        start = next(r["start"] for r in self.manifest["regions"] if r["kind"] == "panes")
        altered[start] |= 0x80
        with self.assertRaisesRegex(ValueError, "brush reuse"):
            verify.shared(altered, self.manifest, verify.pe(altered), verify.elf(self.linux))

    def test_misdirected_native_calls_are_rejected_even_with_matching_core(self):
        for name, offset in self.manifest["calls"].items():
            with self.subTest(call=name):
                altered = bytearray(self.original)
                altered[offset + 1] ^= 1
                with self.assertRaisesRegex(ValueError, "does not call"):
                    verify.shared(altered, self.manifest, verify.pe(altered), verify.elf(self.linux))

    def test_shared_code_must_be_executable_in_both_views(self):
        windows, linux = verify.pe(self.original), verify.elf(self.linux)
        for image in (windows, linux):
            with self.subTest(platform=image["entry"]):
                short = {**image, "rx": (image["rx"][0], image["entry"] + 1)}
                if image is linux:
                    short["rx"] = (linux["entry"], linux["rx"][1])
                with self.assertRaisesRegex(ValueError, "executable mapping"):
                    verify.shared(self.original, self.manifest,
                                  short if image is windows else windows, short if image is linux else linux)

    def test_tampering_is_rejected(self):
        altered = bytearray(self.original)
        altered[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            verify.extract(altered, self.manifest)

    def test_missing_and_duplicate_marker(self):
        for data in (self.original.replace(verify.MARKER, b"_" * len(verify.MARKER)),
                     verify.MARKER + self.original):
            with self.subTest(length=len(data)):
                with self.assertRaisesRegex(ValueError, "exactly one"):
                    verify.extract(data, self.adjusted(data))

    def test_cut_must_include_exactly_the_marker(self):
        manifest = {**self.manifest, "cutOffset": self.manifest["cutOffset"] + 1}
        with self.assertRaisesRegex(ValueError, "Cut offset"):
            verify.extract(self.original, manifest)

    def test_elf_must_follow_without_padding(self):
        altered = bytearray(self.original)
        altered[self.manifest["cutOffset"]] = 0
        with self.assertRaisesRegex(ValueError, "immediately"):
            verify.extract(altered, self.adjusted(altered))

    def test_out_of_bounds_pe_header(self):
        altered = bytearray(self.original)
        struct.pack_into("<I", altered, 60, 0xFFFFFFF0)
        with self.assertRaises(ValueError):
            verify.pe(altered)

    def test_writable_executable_pe_is_rejected(self):
        altered = bytearray(self.original)
        flags = 0x40 + 24 + 240 + 36
        struct.pack_into("<I", altered, flags, 0xE0000020)
        with self.assertRaisesRegex(ValueError, "Writable executable"):
            verify.pe(altered)

    def test_writable_executable_elf_is_rejected(self):
        altered = bytearray(self.linux)
        struct.pack_into("<I", altered, 64 + 2 * 56 + 4, 7)
        with self.assertRaisesRegex(ValueError, "Writable executable"):
            verify.elf(altered)

    def test_truncated_elf_is_rejected(self):
        for length in (0, 63, 180, len(self.linux) - 1):
            with self.subTest(length=length):
                with self.assertRaises(ValueError):
                    verify.elf(self.linux[:length])


if __name__ == "__main__":
    unittest.main()
