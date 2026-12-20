import pytest
from helpers import make_phrase_doc

import readbuddy.phrases as phrases
from readbuddy.phrases import build_list, load_list, normalize, parse_doc, save_list

ROWS = [('107', 'HAVE TO', '83092'), ('165', 'THERE IS/ARE', '59833'), ('892', 'USED TO (PAST)', '14411'),
        ('1920', "A GOOD/GREAT DEAL ('MUCH')", '5126'), ('2752', 'USED TO (ACCUSTOMED)', '2831'),
        ('3733', 'DO(ING) SO', '1647'), ('3947', "I'M AFRAID", '1495'), ('5504', 'COME ABOUT', '787')]


def test_parse_doc():
    rows = parse_doc(make_phrase_doc(ROWS))
    assert len(rows) == 8
    assert rows[0] == (107, 'HAVE TO', 83092)
    assert rows[3] == (1920, "A GOOD/GREAT DEAL ('MUCH')", 5126)
    assert rows[-1] == (5504, 'COME ABOUT', 787)


def test_normalize():
    assert normalize('UP TO (MAXIMUM)') == ['up to']
    assert normalize('THERE IS/ARE') == ['there is', 'there are']
    assert normalize("A GOOD/GREAT DEAL ('MUCH')") == ['a good deal', 'a great deal']
    assert normalize('DO(ING) SO') == ['do so']
    assert normalize('SUCH A(N)') == ['such a']
    assert normalize("I'M AFRAID") == ["i'm afraid"]
    assert normalize('TO COME (FUTURE)') == ['to come']


def test_build_list_merges_and_keeps_best_rank():
    rows = build_list(make_phrase_doc(ROWS))
    d = {ph: r for r, ph, _ in rows}
    assert len(rows) == 9                      # 8 行：两处斜杠各多一条，USED TO 两个义项合并
    assert d['used to'] == 892 and d['there is'] == d['there are'] == 165 and d['a great deal'] == 1920
    assert [r for r, _, _ in rows] == sorted(r for r, _, _ in rows)


def test_save_and_load(tmp_path):
    rows = build_list(make_phrase_doc(ROWS))
    save_list(rows, tmp_path / 'p.tsv')
    assert (tmp_path / 'p.tsv').read_text('utf-8').splitlines()[0] == '107\thave to\t83092'
    assert load_list(tmp_path / 'p.tsv') == {ph: r for r, ph, _ in rows}
    assert load_list(tmp_path / 'none.tsv') == {}


def test_fetch_list_downloads_once(tmp_path, monkeypatch):
    calls = []

    def fake(url, path):
        calls.append(url)
        with open(path, 'wb') as f:
            f.write(make_phrase_doc(ROWS))
    monkeypatch.setattr(phrases.urllib.request, 'urlretrieve', fake)
    tsv = phrases.fetch_list(tmp_path / 'd')
    assert tsv == tmp_path / 'd' / 'phrase-list.tsv' and load_list(tsv)['come about'] == 5504
    phrases.fetch_list(tmp_path / 'd')
    assert calls == [phrases.PHRASE_LIST_URL]               # .doc 已在就不再下载，只重新解析
    assert not list((tmp_path / 'd').glob('*.part'))


def test_fetch_list_errors_are_friendly(tmp_path, monkeypatch):
    import urllib.error

    def boom(url, path):
        with open(path, 'wb') as f:
            f.write(b'half')
        raise urllib.error.URLError('no route')
    monkeypatch.setattr(phrases.urllib.request, 'urlretrieve', boom)
    with pytest.raises(RuntimeError, match='下载 PHRASE List 失败'):
        phrases.fetch_list(tmp_path / 'd1')
    assert not list((tmp_path / 'd1').iterdir())
    (tmp_path / 'd2').mkdir()
    (tmp_path / 'd2' / 'phrase-list.doc').write_bytes(b'\x00garbage\x00')
    with pytest.raises(RuntimeError, match='解析不出短语'):
        phrases.fetch_list(tmp_path / 'd2')
