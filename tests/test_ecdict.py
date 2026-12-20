import pytest

from readbuddy.ecdict import BEYOND, Dictionary, freq_level


def test_levels(dic):
    assert dic.level('truth') == 0          # 中考词
    assert dic.level('fortune') == 1        # 高考
    assert dic.level('impatiently') == 2    # 四级
    assert dic.level('universally') == 4    # 考研
    assert dic.level('chaise') == BEYOND    # 没有词表标签、词频低
    assert dic.level('okay') == 0           # 没有词表标签、但很常用
    assert dic.level('aback') == 5          # 无标签、词频 11826 → 5 档
    assert dic.level('universal') == 0      # 无标签、词频 900 → 基础
    assert dic.level('zzzz') == BEYOND


def test_lowercase_entry_wins(dic):
    assert dic.entry('Truth').translation == 'n. 真理；事实'


def test_resolve(dic):
    assert dic.resolve('acknowledged') == 'acknowledge'    # 只是变形记录 → 原形
    assert dic.resolve('Putting') == 'put'
    assert dic.resolve('putting', 'put') == 'put'
    assert dic.resolve('roots', 'root') == 'root'
    assert dic.resolve('zzzz') is None


def test_short_def_and_phonetic(dic):
    assert dic.short_def('fortune') == 'n. 财富；运气'     # [网络] 行被去掉
    assert dic.short_def('universal') == 'a. 宇宙的，全世界的，普遍的，一般的'
    assert dic.short_def('hastily') == 'adv. 不耐烦，忍受不了，急躁，迫切'    # 逐条去领域标签，不占义项名额
    assert dic.short_def('generic') == 'n. 通用的，万能的'
    assert dic.phonetic('truth') == '/tru:θ/'
    assert dic.phonetic('okay') == ''
    assert dic.short_def('zzzz') == ''


def test_missing_db(tmp_path):
    with pytest.raises(FileNotFoundError):
        Dictionary(tmp_path / 'none.db')


def test_short_def_truncates(dic):
    s = dic.short_def('wordy', max_len=20)
    assert len(s) == 20 and s.endswith('…')


def test_fetch_network_error_is_friendly(tmp_path, monkeypatch, capsys):
    import urllib.error

    import readbuddy.cli as cli
    import readbuddy.ecdict as ecdict

    def boom(url, path):
        raise urllib.error.URLError('no route')
    monkeypatch.setattr(ecdict.urllib.request, 'urlretrieve', boom)
    with pytest.raises(RuntimeError, match='下载 ECDICT 失败'):
        ecdict.fetch(tmp_path / 'd1')
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'd2'))
    assert cli.main(['fetch-dict']) == 1
    err = capsys.readouterr().err
    assert '错误：下载 ECDICT 失败' in err and '请检查网络后重试' in err and 'Traceback' not in err
    assert not list((tmp_path / 'd2').glob('ecdict.*'))


def test_freq_level():
    assert [freq_level(r) for r in (1, 3000, 3001, 6000, 10000, 15000, 25000, 25001, 0)] == [0, 0, 3, 3, 4, 5, 6, 7, 7]
