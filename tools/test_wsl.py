"""Transfer only project test files through stdin; no Windows drive mounts."""

import argparse
import io
import pathlib
import subprocess
import tarfile

ROOT = pathlib.Path(__file__).resolve().parents[1]


def run_tests(distro, assets, results):
    files = {
        "release-the-penguin.exe": assets / "release-the-penguin.exe",
        "manifest.json": assets / "manifest.json",
        "native_probe.py": ROOT / "tests" / "native_probe.py",
        "run_linux.py": ROOT / "tests" / "run_linux.py",
    }
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, path in files.items():
            contents = path.read_bytes()
            entry = tarfile.TarInfo(name)
            entry.size = len(contents)
            entry.mode = 0o600
            archive.addfile(entry, io.BytesIO(contents))
    command = ["wsl.exe", "-d", distro, "--cd", "/home/penguin/project", "--exec"]
    subprocess.run(command + ["tar", "-xf", "-"], input=buffer.getvalue(), check=True, timeout=30)
    subprocess.run(command + ["python3", "run_linux.py"], check=True, timeout=90)
    results.mkdir(parents=True, exist_ok=True)
    for label in ("xvfb", "wslg"):
        for name in ("native-result.json", "linux-before.png", "linux-after.png", "linux-repaint.png"):
            result = subprocess.run(command + ["cat", f"evidence-{label}/{name}"],
                                    check=True, capture_output=True, timeout=10)
            (results / f"{label}-{name}").write_bytes(result.stdout)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--distro", default="PenguinTest")
    run_tests(parser.parse_args().distro, ROOT / "site" / "assets", ROOT / "test-results" / "linux")
