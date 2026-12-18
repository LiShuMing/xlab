import io

import pytest
from toydb.storages import JSONStorage


def test_json_storage_context_manager_closes_handle(tmp_path):
    db_file = tmp_path / "db.json"
    with JSONStorage(str(db_file)) as storage:
        storage.write({"_default": {"1": {"name": "alice"}}})
        assert not storage._handle.closed
        assert storage.read() == {"_default": {"1": {"name": "alice"}}}

    assert storage._handle.closed


def test_json_storage_read_only_write_chains_oserror(tmp_path):
    db_file = tmp_path / "readonly.json"
    db_file.write_text("{}", encoding="utf-8")

    with (
        JSONStorage(str(db_file), access_mode="r") as storage,
        pytest.raises(OSError, match="Cannot write to the database") as exc_info,
    ):
        storage.write({"_default": {}})

    assert isinstance(exc_info.value.__cause__, io.UnsupportedOperation)
