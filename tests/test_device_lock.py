import os
from contextlib import ExitStack
from pathlib import Path

import pytest

from scarf.device import Device, DeviceLocked, device_lock, lock_file


def test_lock_file_uses_target_as_file_name(tmp_path):
    assert lock_file("192.0.2.10", tmp_path) == tmp_path / "192.0.2.10.lock"


def test_device_lock_writes_pid_and_releases_lock(tmp_path):
    device = Device("192.0.2.10")
    path = lock_file(device.target, tmp_path)

    with ExitStack() as stack:
        stack.enter_context(device_lock(device, tmp_path))
        assert path.read_text() == str(os.getpid())
        with pytest.raises(DeviceLocked, match="another command may be running"):
            stack.enter_context(device_lock(device, tmp_path))

    with device_lock(device, tmp_path):
        assert path.exists()


def test_device_lock_creates_missing_directory(tmp_path):
    lock_dir = tmp_path / "nested" / "locks"
    device = Device("edge-sw.lab")

    with device_lock(device, lock_dir):
        assert Path(lock_dir).is_dir()
