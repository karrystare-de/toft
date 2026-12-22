"""The files module's config: the fetch verbs' limits and the workbook limits it adds."""

from __future__ import annotations

import pytest

from toft import modules
from toft.core.errors import HandlerError
from toft.dispatch import FetchConfig
from toft_files import MODULE
from toft_files.configs import FilesConfig


def test_files_is_a_first_party_plugin_with_its_config():
    assert "files" in modules.FIRST_PARTY  # test_first_party checks the whole list
    assert MODULE.name == "files" and MODULE.config_cls is FilesConfig
    assert sorted(h.name for h in MODULE.handlers) == [
        "files.fetch_all",
        "files.fetch_many",
        "files.fetch_one",
        "files.pack",
        "files.show",
        "files.unpack",
        "files.write",
    ]


def test_the_config_adds_the_workbook_limits_to_the_fetch_limits():
    config = FilesConfig()
    assert isinstance(config, FetchConfig)
    assert config.max_unpack_bytes == 10 * 2**30  # 10 GiB
    assert config.max_shared_strings_bytes == 512 * 2**20  # 512 MiB
    assert config.max_csv_row_bytes == 64 * 2**20  # 64 MiB
    assert config.max_csv_columns == 16_384  # a worksheet's
    assert FilesConfig.from_dict({"max_unpack_bytes": 2**20}).max_unpack_bytes == 2**20


@pytest.mark.parametrize(
    "name", ["max_unpack_bytes", "max_shared_strings_bytes", "max_csv_row_bytes", "max_csv_columns"]
)
def test_a_limit_below_one_is_invalid_config(name):
    with pytest.raises(HandlerError) as caught:
        FilesConfig(**{name: 0})
    assert caught.value.code == "INVALID_CONFIG" and name in caught.value.hint
