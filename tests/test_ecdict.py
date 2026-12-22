from pathlib import Path

import pytest
from helpers import CEFRJ_CSV, write_legacy_db

from readbuddy.ecdict import BEYOND, CEFRJ_URL, ZIPF_BANDS, Dictionary, fetch_cefrj, freq_level, load_cefrj, zipf_level


def test_levels_without_cefrj(dic):
    """没有 CEFR-J 词表（data/cefrj.csv）：考试标签和 wordfreq 词频档取较低，不报错。"""
    assert dic.cefrj == {}
    assert dic.level('truth') == 0          # 中考词
    assert dic.level('fortune') == 1        # 高考
    assert dic.level('impatiently') == 2    # 四级（词频档是 GRE，取较低）
    assert dic.level('universally') == 4    # 考研
    assert dic.level('cute') == 2           # 标签是雅思，但很常用（Zipf 4.65 → 四级）
    assert dic.level('excited') == 2        # 没有标签：按 wordfreq（Zipf 4.74），不再按 ECDICT 的词频名次
    assert dic.level('chaise') == 6         # 没有标签，Zipf 2.64 → GRE
    assert dic.level('zzzz') == BEYOND      # 都查不到 → 超纲


def test_zipf_bands():
    assert ZIPF_BANDS == [(5.0, 0), (4.5, 2), (4.0, 3), (3.5, 4), (3.0, 5), (2.5, 6)]
    assert [zipf_level(w) for w in ('the', 'texted', 'shelling', 'chaise', 'zzzz')] == [0, 5, 5, 6, BEYOND]


def test_levels_with_cefrj(dic_path, tmp_path):
    cj = tmp_path / 'cj.csv'
    cj.write_text(CEFRJ_CSV, encoding='utf-8')
    d = Dictionary(dic_path, cj)
    try:
        assert d.cefrj['ok'] == d.cefrj['okay'] == 0 and 'bogus' not in d.cefrj     # 异体各算一个；C1 不认
        assert d.cefrj['shell'] == 1                                                # 几个词性取最低的一档
        assert d.level('cute') == 0 and d.level('excited') == 0                     # A1：比考试标签、词频都低
        assert d.level('impatiently') == 2                                          # B2（六级），考试标签四级更低
        assert d.level('truth') == 0                                                # A2（高考），考试标签中考更低
        assert d.level('comes') == 0                # CEFR-J 只按原词查（comes 查不到）；没有标签，借原形 come 的
        assert d.level('shelling', 'NOUN') == 5     # 名词化的 -ing：不借 shell 的 CEFR-J 和标签，按词频（Zipf 3.18）
        assert d.level('chaise') == 6               # CEFR-J 查不到：考试标签和词频
    finally:
        d.close()


def test_cefrj_file_next_to_db_and_broken_file(dic_path):
    (dic_path.parent / 'cefrj.csv').write_text(CEFRJ_CSV, encoding='utf-8')
    d = Dictionary(dic_path)                                    # 默认读词库同目录的 cefrj.csv
    assert d.level('cute') == 0
    d.close()
    (dic_path.parent / 'cefrj.csv').write_bytes(b'\xff\xfe\x00garbage')
    d = Dictionary(dic_path)                                    # 读不了：不用 CEFR-J，不报错
    assert d.cefrj == {} and d.level('cute') == 2
    d.close()


def test_inflection_base_and_lemma(dic):
    assert dic.inflection_base('comes') == 'come' and dic.lemma('comes') == 'come'     # 三单
    assert dic.inflection_base('rang') == 'ring' and dic.level('rang') == 0            # 过去式：借 ring 的标签
    assert dic.inflection_base('getting', 'AUX') == 'get'                              # -ing 当动词用才算变形
    assert dic.inflection_base('getting') is None and dic.inflection_base('getting', 'NOUN') is None
    assert dic.inflection_base('shelling', 'NOUN') is None and dic.lemma('shelling', 'NOUN') == 'shelling'
    assert dic.inflection_base('longing', 'NOUN') is None and dic.level('longing', 'NOUN') == 3   # 自己的标签：六级
    assert dic.inflection_base('excited', 'ADJ') is None and dic.lemma('excited') == 'excited'   # 原形就是自己
    assert dic.inflection_base('truth') is None and dic.lemma('Truth') == 'truth'
    assert dic.lemma('zzzz') == 'zzzz'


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


def test_oxford_collins_not_used_for_levels(dic):
    assert dic.entry('can').oxford == 1 and dic.entry('can').collins == 2      # 两列照样读
    assert dic.level('cannot') == 0          # 没标签：按词频（Zipf 5.11 ≥ 5.0 → 基础），不靠牛津 3000
    assert dic.level('hastily') == 5         # 没标签：Zipf 3.30 → 雅思/托福


def test_legacy_db_still_levels(tmp_path):
    d = Dictionary(write_legacy_db(tmp_path / 'old.db'))
    try:
        assert d.legacy
        assert d.level('cannot') == 0 and d.level('truth') == 0          # 旧库照样定级（定级不用 oxford、collins）
        assert d.entry('can').collins == 0
    finally:
        d.close()


def test_load_cefrj(tmp_path):
    p = tmp_path / 'c.csv'
    p.write_text('\ufeff' + CEFRJ_CSV + 'broken line without columns\n,noun,A1,,,\n', encoding='utf-8')
    cj = load_cefrj(p)
    assert cj['come'] == 0 and cj['impatiently'] == 3 and cj['shell'] == 1 and '' not in cj and 'bogus' not in cj


def test_fetch_cefrj(tmp_path, monkeypatch, capsys):
    import urllib.error

    import readbuddy.ecdict as ecdict
    urls = []

    def fake(url, path):
        urls.append(url)
        Path(path).write_text(CEFRJ_CSV, encoding='utf-8')
    monkeypatch.setattr(ecdict.urllib.request, 'urlretrieve', fake)
    p = fetch_cefrj(tmp_path / 'd')
    assert p == tmp_path / 'd' / 'cefrj.csv' and load_cefrj(p)['cute'] == 0 and urls == [CEFRJ_URL]
    assert CEFRJ_URL.endswith('olp-en-cefrj/master/cefrj-vocabulary-profile-1.5.csv')
    fetch_cefrj(tmp_path / 'd')                                     # 已下载：跳过
    assert len(urls) == 1 and 'CEFR-J 词表' in capsys.readouterr().err

    def boom(url, path):
        raise urllib.error.URLError('no route')
    monkeypatch.setattr(ecdict.urllib.request, 'urlretrieve', boom)
    with pytest.raises(RuntimeError, match='下载 CEFR-J 词表失败'):
        fetch_cefrj(tmp_path / 'e')
    monkeypatch.setattr(ecdict.urllib.request, 'urlretrieve', lambda url, path: Path(path).write_text('<html>', 'utf-8'))
    with pytest.raises(RuntimeError, match='没有词条'):
        fetch_cefrj(tmp_path / 'e')                                 # 下载到的不是词表（网页等）：不留文件
    assert not list((tmp_path / 'e').iterdir())


def test_new_db_not_legacy(dic):
    assert not dic.legacy


def test_senses_keep_pos_lines(dic):
    assert dic.senses('can') == ['vt. 装罐', 'n. 罐头，容器', 'aux. 能，可以']     # [计] 行丢掉
    assert dic.dict_def('can') == 'vt. 装罐\nn. 罐头，容器\naux. 能，可以'
    assert dic.short_def('can') == 'vt. 装罐；n. 罐头，容器'                       # 旧的两行短释义不变
    assert dic.senses('a.m.') == ['上午，午前'] and dic.senses('zzzz') == []


def test_best_sense_by_pos():
    from readbuddy.ecdict import best_sense
    lines = ['vt. 装罐', 'n. 罐头，容器', 'aux. 能，可以']
    assert best_sense(lines, 'AUX') == 2
    assert best_sense(lines, 'NOUN') == 1
    assert best_sense(lines, 'VERB') == 0
    assert best_sense(['n. 希望', 'v. 希望，期望'], 'AUX') == 1          # 没有 aux. 行就退到 v.
    assert best_sense(['n./v. 希望'], 'VERB') == 0
    assert best_sense(lines, 'X') == 0 and best_sense(['上午'], 'NOUN') == 0 and best_sense([], 'NOUN') == 0


def test_common_def_and_polysemous(dic):
    assert dic.common_def('address', 'VERB') == 'vt. 发表(演说或讲话)，对付，写地址；n. 住址，演说，举止，灵巧'
    assert dic.common_def('address', 'NOUN') == 'n. 住址，演说，举止，灵巧；vt. 发表(演说或讲话)，对付，写地址'
    s = dic.common_def('wordy', max_len=20)
    assert len(s) == 20 and s.endswith('…')
    assert dic.common_def('zzzz') == ''
    assert dic.polysemous('address') and dic.polysemous('universal')     # 2 行；1 行 4 个义项
    assert not dic.polysemous('truth') and not dic.polysemous('quickly') and not dic.polysemous('zzzz')
