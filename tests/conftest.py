"""公共夹具。"""
import pytest
from helpers import write_ecdict_csv

from readbuddy.ecdict import Dictionary, build_db


@pytest.fixture
def dic_path(tmp_path):
    csv_path = tmp_path / 'ecdict.csv'
    write_ecdict_csv(csv_path)
    db = tmp_path / 'ecdict.db'
    build_db(csv_path, db)
    return db


@pytest.fixture
def dic(dic_path):
    d = Dictionary(dic_path)
    yield d
    d.close()


@pytest.fixture(autouse=True)
def _no_jev(monkeypatch):
    """./dev 会载入 .env：清掉 READBUDDY_JEV_*，测试里一律不连真的 Jev（要测 Jev 的用例自己给配置和假接口）。"""
    import os
    for k in list(os.environ):
        if k.startswith('READBUDDY_JEV_'):
            monkeypatch.delenv(k)
