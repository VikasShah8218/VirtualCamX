"""Settings: the data folder must not follow a DATA_DIR inherited from a parent process (e.g. USM)."""
from pathlib import Path

from settings.settings import VcamSettings


def test_inherited_data_dir_is_ignored(monkeypatch):
    monkeypatch.setenv("DATA_DIR", r"E:\Drive-1\USM-Data")
    monkeypatch.delenv("VCAMX_DATA_DIR", raising=False)
    s = VcamSettings(_env_file=None)
    assert s.data_dir == Path("data")


def test_vcamx_data_dir_is_used(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", r"E:\Drive-1\USM-Data")
    monkeypatch.setenv("VCAMX_DATA_DIR", str(tmp_path))
    s = VcamSettings(_env_file=None)
    assert s.data_dir == tmp_path
