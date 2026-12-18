"""Run the extracted file as Linux code, first in Xvfb and then in WSLg."""

import hashlib
import json
import os
import pathlib
import subprocess

root = pathlib.Path(__file__).resolve().parent
assert os.getuid() != 0
mounts = [line.split() for line in pathlib.Path("/proc/mounts").read_text().splitlines()]
assert not any(item[1] in ("/mnt/c", "/mnt/f") or item[2] == "drvfs" for item in mounts)
manifest = json.loads((root / "manifest.json").read_text())
original = (root / "release-the-penguin.exe").read_bytes()
marker = manifest["marker"].encode("ascii")
assert original.count(marker) == 1
cut = original.index(marker) + len(marker)
assert cut == manifest["cutOffset"]
linux = original[cut:]
assert linux[:4] == b"\x7fELF"
assert hashlib.sha256(linux).hexdigest() == manifest["linuxSha256"]
target = root / "penguin-linux"
target.write_bytes(linux)
target.chmod(0o700)

environment = {key: value for key, value in os.environ.items()
               if key not in ("LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT")}
for bad_display in ("invalid", "127.0.0.1:99", ":9876"):
    negative = subprocess.run([str(target)], env={**environment, "DISPLAY": bad_display},
                              capture_output=True, timeout=5)
    assert negative.returncode == 1, (negative.returncode, negative.stderr)
    assert b"X11 setup failed" in negative.stderr
for label, prefix in (
    ("xvfb", ["xvfb-run", "-a", "-s", "-screen 0 640x480x24 -nolisten tcp"]),
    ("wslg", []),
):
    subprocess.run(prefix + ["python3", str(root / "native_probe.py"), str(target),
                            "--output", str(root / ("evidence-" + label))],
                   env=environment, check=True, timeout=30)
assert (root / "release-the-penguin.exe").read_bytes() == original
print("Linux extraction, failure path, authenticated Xvfb, and WSLg checks passed.")
