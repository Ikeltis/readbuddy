"""命令行的长难句：translate 默认顺带做、--no-long、long 子命令补做、--dry-run 单独一行预估、ping 同时测 Jev。"""
import json

import pytest
from helpers import LONG_BODY, FakeLLM, make_epub, web_responder

import readbuddy.cli as cli
from readbuddy.model import Book

TOC = [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2'), ('Chapter III', 'text.xhtml#ch3')]
NO_LLM = (lambda *a: (_ for _ in ()).throw(AssertionError('不该调用大模型')))


@pytest.fixture
def env(tmp_path, monkeypatch, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    monkeypatch.setenv('READBUDDY_DATA', str(data))
    llm = FakeLLM(web_responder)
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: llm)
    epub = make_epub(tmp_path / 'Long Book.epub', {'text.xhtml': LONG_BODY}, TOC)
    return tmp_path, epub, llm


def longs(out) -> dict[str, int]:
    return {ch.id: sum(len(p.analyses) for p in ch.paras) for ch in Book.load(out / 'book.json').chapters if ch.long_done}


def test_translate_does_long_by_default(env, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '1-2']) == 0
    assert longs(out) == {'c1': 1, 'c2': 0}
    assert json.loads((out / 'report.json').read_text('utf-8'))['long'] == 1
    err = capsys.readouterr().err
    assert '长难句：候选句 1 句' in err and '长难句：标出 1 句' in err
    assert 'class="ls"' in (out / 'c1.html').read_text('utf-8')


def test_no_long_option(env, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--no-long']) == 0
    assert longs(out) == {} and all(c[2] != 'LongOut' for c in llm.calls)
    assert '长难句' not in capsys.readouterr().err


def test_dry_run_shows_long_estimate_line(env, monkeypatch, capsys):
    tmp_path, epub, _ = env
    monkeypatch.setattr(cli, 'make_llm', NO_LLM)
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    err = capsys.readouterr().err
    assert '预估：' in err and '长难句：候选句 2 句；claude-sonnet-5-5 判定和解析，约 $' in err


def test_dry_run_with_jev_configured(env, monkeypatch, capsys):
    tmp_path, epub, _ = env
    monkeypatch.setattr(cli, 'make_llm', NO_LLM)
    monkeypatch.setenv('READBUDDY_JEV_BASE_URL', 'https://jev.example.com/v1/systemone')
    monkeypatch.setenv('READBUDDY_JEV_API_KEY', 'SECRET-JEV')
    monkeypatch.setenv('READBUDDY_JEV_MODEL', 'jev-latest')
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    err = capsys.readouterr().err
    assert '长难句：候选句 2 句；Jev 判定（约 1,160 tokens）+ claude-sonnet-5-5 解析' in err and 'SECRET-JEV' not in err


def test_long_command_supplements_then_nothing_left(env, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--no-long', '--chapters', '1,3']) == 0
    llm.calls.clear()
    assert cli.main(['long', str(epub), '-o', str(out), '--yes']) == 0
    assert longs(out) == {'c1': 1, 'c3': 1} and {c[2] for c in llm.calls} == {'LongOut'}
    err = capsys.readouterr().err
    assert '补做长难句：2 章' in err and '全书共标出长难句 2 句' in err
    assert cli.main(['long', str(epub), '-o', str(out), '--yes']) == 0
    assert '没有要补做的章节' in capsys.readouterr().err


def test_long_command_chapters_and_dry_run(env, monkeypatch, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    cli.main(['translate', str(epub), '-o', str(out), '--yes', '--no-long'])
    monkeypatch.setattr(cli, 'make_llm', NO_LLM)
    assert cli.main(['long', str(epub), '-o', str(out), '--chapters', '3', '--dry-run']) == 0
    assert '补做长难句：1 章' in capsys.readouterr().err and longs(out) == {}


def test_long_command_needs_book_json(env, capsys):
    tmp_path, epub, _ = env
    assert cli.main(['long', str(epub), '-o', str(tmp_path / 'nothing'), '--yes']) == 1
    assert '先用 translate 翻译' in capsys.readouterr().err


def test_long_command_default_out_dir(env, monkeypatch, capsys):
    tmp_path, epub, _ = env
    monkeypatch.chdir(tmp_path)
    assert cli.main(['translate', str(epub), '--yes', '--no-long', '--chapters', '1']) == 0
    assert cli.main(['long', str(epub), '--yes']) == 0
    assert longs(tmp_path / 'out' / 'long-book') == {'c1': 1}


def test_ping_also_tests_jev(env, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'ping', lambda settings, make: (True, '连接正常：m @ h'))
    assert cli.main(['ping']) == 0 and 'Jev' not in capsys.readouterr().err       # 没配置 Jev：只测主模型
    monkeypatch.setenv('READBUDDY_JEV_BASE_URL', 'https://jev.example.com/v1/systemone')
    monkeypatch.setenv('READBUDDY_JEV_API_KEY', 'k')
    monkeypatch.setenv('READBUDDY_JEV_MODEL', 'jev-latest')
    monkeypatch.setattr(cli, 'jev_ping', lambda s: (False, 'Jev 连接失败：Jev 接口出错（403）'))
    assert cli.main(['ping']) == 1 and 'Jev 连接失败' in capsys.readouterr().err


def test_long_command_reports_chapter_that_no_longer_matches(env, capsys):
    tmp_path, epub, llm = env
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--no-long', '--chapters', '1,3']) == 0
    raw = json.loads((out / 'book.json').read_text('utf-8'))
    for p in raw['chapters'][1]['paras']:                                     # c3 的段落编号整体后移一位
        p['id'] = 'c3-p' + str(int(p['id'].rsplit('-p', 1)[1]) + 1)
    (out / 'book.json').write_text(json.dumps(raw), encoding='utf-8')
    assert cli.main(['long', str(epub), '-o', str(out), '--yes']) == 0
    assert longs(out) == {'c1': 1}
    assert '第 3 章原文和已译版本对不上，跳过；请重新翻译这一章' in capsys.readouterr().err


def test_long_command_checks_book_json_before_analysis(env, monkeypatch, capsys):
    import readbuddy.pipeline as pipeline
    tmp_path, epub, _ = env
    monkeypatch.setattr(pipeline, 'analyze', NO_LLM)                         # 全书分析（spaCy，约 20 秒）不该跑
    assert cli.main(['long', str(epub), '-o', str(tmp_path / 'none')]) == 1
    assert '先用 translate 翻译，再补做长难句' in capsys.readouterr().err
