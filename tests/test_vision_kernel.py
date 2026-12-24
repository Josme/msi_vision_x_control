"""Compile the real register routines against simulated EC ports when cc is available."""
import base64
import hashlib
from io import BytesIO
from pathlib import Path
import shutil
import subprocess

import pytest

from tools import build_vision


def test_fetch_requires_matching_kernel_and_source(monkeypatch):
    source = b"test driver"
    requests = []

    def fetch(url, timeout):
        requests.append(url)
        return BytesIO(base64.b64encode(source))

    monkeypatch.setattr(build_vision, "urlopen", fetch)
    with pytest.raises(ValueError, match="--source"):
        build_vision.fetch_source("6.8.0")
    assert not requests
    with pytest.raises(ValueError, match="校验失败"):
        build_vision.fetch_source("7.0.0")
    monkeypatch.setattr(build_vision, "LINUX_70_SHA256", hashlib.sha256(source).hexdigest())
    assert build_vision.fetch_source("7.0.0") == source.decode()


@pytest.mark.skipif(not shutil.which("cc"), reason="C compiler unavailable")
def test_vision_io(tmp_path):
    include = tmp_path / "linux"
    include.mkdir()
    (include / "dmi.h").touch()
    executable = tmp_path / "vision-io"
    subprocess.run(
        ["cc", "-Wall", "-Werror", "-I", tmp_path, Path(__file__).with_name("vision_io.c"),
         "-o", executable],
        check=True,
    )
    subprocess.run([executable], check=True)
