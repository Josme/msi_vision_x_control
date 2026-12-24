"""Compile the real register routines against simulated EC ports when cc is available."""
from pathlib import Path
import shutil
import subprocess

import pytest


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
