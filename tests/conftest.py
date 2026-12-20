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
