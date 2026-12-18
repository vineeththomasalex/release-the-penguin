"""Rebuild just the drawing origin differently and measure both native windows."""

import argparse
import json
import shutil
import subprocess
import sys

from build import ASSETS, ORIGIN, OUT, ROOT, build_image
from test_wsl import run_tests
from verify import elf, extract, pe, require, shared


def measure(distro, assets, output, manifest, shift):
    windows = output / "windows"
    linux = output / "linux"
    subprocess.run([sys.executable, ROOT / "tests" / "native_probe.py",
                    assets / "release-the-penguin.exe", "--output", windows],
                   check=True, timeout=30)
    run_tests(distro, assets, linux)
    measurements = {}
    penguins = set()
    for platform, path, expected, digest in (
        ("windows", windows / "native-result.json", 24, "originalSha256"),
        ("xvfb", linux / "xvfb-native-result.json", 44, "linuxSha256"),
        ("wslg", linux / "wslg-native-result.json", 44, "linuxSha256"),
    ):
        result = json.loads(path.read_text())
        require(result["sha256"] == manifest[digest], f"Wrong {platform} image under test")
        require(result["leftEdges"] == [expected + shift] * 2,
                f"Unexpected {platform} left edges: {result['leftEdges']}")
        measurements[platform] = result["leftEdges"][0]
        penguins.add(result["penguinDigest"])
    require(len(penguins) == 1, "Open Windows panes must reveal the exact Linux penguin")
    return measurements


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--distro", default="PenguinTest")
    args = parser.parse_args()
    results = ROOT / "test-results"
    proof = OUT / "proof"
    original, manifest = build_image()
    require(original == (ASSETS / "release-the-penguin.exe").read_bytes()
            and manifest == json.loads((ASSETS / "manifest.json").read_text()),
            "Rebuild the published assets before comparing them")
    variant, variant_manifest = build_image(origin=ORIGIN + 8, output=proof)
    for data, info in ((original, manifest), (variant, variant_manifest)):
        shared(data, info, pe(data), elf(extract(data, info)))
    changed = [i for i, (a, b) in enumerate(zip(original, variant, strict=True)) if a != b]
    require(len(changed) == 1, f"Expected a single changed instruction byte, found {len(changed)}")
    offset = changed[0]
    core = next(r for r in manifest["regions"] if r["kind"] == "shared")
    require(core["start"] <= offset < manifest["toggleOffset"]
            and (original[offset], variant[offset]) == (ORIGIN, ORIGIN + 8),
            "The sole change must be the shared renderer's X origin")
    (proof / "release-the-penguin.exe").write_bytes(variant)
    (proof / "manifest.json").write_text(json.dumps(variant_manifest))

    # Run the release last so the dedicated distro retains the normal file.
    shifted = measure(args.distro, proof, results / "shifted", variant_manifest, 8)
    baseline = measure(args.distro, ASSETS, results, manifest, 0)
    report = {"originalSha256": manifest["originalSha256"], "byteOffset": offset, "samePenguin": True,
              "from": original[offset], "to": variant[offset], "baseline": baseline, "shifted": shifted}
    for folder, label in ((results, "native"), (results / "shifted", "shifted")):
        for state, suffix in (("before", ""), ("after", "-clicked")):
            shutil.copyfile(folder / "windows" / f"windows-{state}.png", ASSETS / f"windows-{label}{suffix}.png")
            shutil.copyfile(folder / "linux" / f"wslg-linux-{state}.png", ASSETS / f"linux-{label}{suffix}.png")
    (ASSETS / "proof.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
