import json
import re

import pytest
from helpers import IDS, FakeLLM, make_epub

import readbuddy.cli as cli
from readbuddy.glossary import NameOut, NamesOut, TitleOut, TitlesOut
from readbuddy.model import Book
from readbuddy.translate import BatchOut, NoteOut, ParaOut

ZH = '这是一段足够长的中文译文，用来通过长度检查，确保不会被判为可疑的段落。'
BODY = ('<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged, that Mr. Bennet went to London '
        'with a good fortune.</p><p>She was putting down roots.</p>'
        '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>')


def responder(tier, content, schema, use_cache):
    if schema is NamesOut:
        return NamesOut(items=[NameOut(term=t, is_name=True, zh='某名', note='')
                               for t in re.findall(r'^(.+?) ｜ \d+ ｜', content, re.M)])
    if schema is TitlesOut:
        return TitlesOut(items=[TitleOut(id=i, zh='第一章') for i in re.findall(r'^(c\d+) ｜', content, re.M)])
    return BatchOut(paras=[ParaOut(id=i, zh=ZH, notes=[NoteOut(text='universally', lemma='universally', kind='word',
                                                               gloss='普遍地')])
                           for i in IDS.findall(content)])


@pytest.fixture
def env(tmp_path, monkeypatch, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    monkeypatch.setenv('READBUDDY_DATA', str(data))
    epub = make_epub(tmp_path / 'My Book.epub', {'text.xhtml': BODY},
                     [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')])
    return tmp_path, epub


def test_translate_end_to_end(env, monkeypatch):
    tmp_path, epub = env
    llm = FakeLLM(responder)
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: llm)
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes']) == 0
    book = Book.load(out / 'book.json')
    assert [c.title_zh for c in book.chapters] == ['第一章', '第一章']
    p1 = book.chapters[0].paras[0]
    assert p1.status == 'ok' and p1.zh == ZH and p1.sents
    assert [n.lemma for n in p1.notes] == ['universally']
    c1 = (out / 'c1.html').read_text('utf-8')
    assert 'data-book="my-book"' in c1 and 'data-n="c1-p1-n0"' in c1
    assert (out / 'assets/dict.js').exists() and (out / 'index.html').exists()
    report = json.loads((out / 'report.json').read_text('utf-8'))
    assert report['pending'] == [] and 'usage' in report


def test_chapters_option_and_dry_run(env, monkeypatch):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda *a: (_ for _ in ()).throw(AssertionError('不该调用大模型')))
    assert cli.main(['translate', str(epub), '--chapters', '2', '--dry-run']) == 0


def test_render_command(env, monkeypatch):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    out = tmp_path / 'out'
    cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '1'])
    (out / 'c1.html').unlink()
    assert cli.main(['render', str(out / 'book.json')]) == 0
    assert (out / 'c1.html').exists()


def test_missing_dictionary_is_friendly(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'empty'))
    epub = make_epub(tmp_path / 'b.epub', {'a.xhtml': '<p>Hi.</p>'}, [])
    assert cli.main(['translate', str(epub), '--yes']) == 1
    assert 'fetch-dict' in capsys.readouterr().err


def test_parse_chapters():
    assert cli.parse_chapters('1-3,5', 6) == [0, 1, 2, 4]
    assert cli.parse_chapters('9', 3) == []


def test_render_keeps_slug_from_translate(env, monkeypatch):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    out = tmp_path / 'custom-out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '1']) == 0
    (out / 'c1.html').unlink()
    assert cli.main(['render', str(out / 'book.json')]) == 0
    assert 'data-book="my-book"' in (out / 'c1.html').read_text('utf-8')


def test_no_tty_without_yes_exits_friendly(env, monkeypatch, capsys):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda *a: (_ for _ in ()).throw(AssertionError('不该调用大模型')))
    monkeypatch.setattr('builtins.input', lambda *a: (_ for _ in ()).throw(EOFError()))
    assert cli.main(['translate', str(epub), '-o', str(tmp_path / 'o')]) == 1
    assert '--yes' in capsys.readouterr().err


def test_declining_prompt(env, monkeypatch):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda *a: (_ for _ in ()).throw(AssertionError('不该调用大模型')))
    monkeypatch.setattr('builtins.input', lambda *a: 'n')
    assert cli.main(['translate', str(epub), '-o', str(tmp_path / 'o')]) == 0


def test_llm_error_is_friendly(env, monkeypatch, capsys):
    tmp_path, epub = env

    def bad(tier, content, schema, use_cache):
        return cli.LLMError('401')
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(bad))
    assert cli.main(['translate', str(epub), '-o', str(tmp_path / 'o'), '--yes']) == 1
    err = capsys.readouterr().err
    assert '错误：' in err and 'Traceback' not in err


def test_keyboard_interrupt(env, monkeypatch, capsys):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert cli.main(['translate', str(epub), '-o', str(tmp_path / 'o'), '--yes']) == 130
    assert '重跑' in capsys.readouterr().err


def test_dry_run_prints_estimate(env, capsys):
    tmp_path, epub = env
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '预估：' in capsys.readouterr().err


@pytest.mark.parametrize('chapters,written', [(None, True), ('2', False)])
def test_images_only_for_translated_chapters(tmp_path, monkeypatch, dic_path, chapters, written):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    monkeypatch.setenv('READBUDDY_DATA', str(data))
    body = BODY.replace('<p>She was', '<p><img src="img/a.png"/></p><p>She was')
    epub = make_epub(tmp_path / 'i.epub', {'text.xhtml': body},
                     [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')],
                     images={'img/a.png': b'PNG'})
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    out = tmp_path / 'out'
    args = ['translate', str(epub), '-o', str(out), '--yes'] + (['--chapters', chapters] if chapters else [])
    assert cli.main(args) == 0
    img = out / 'images/a.png'
    assert img.exists() == written
    if written:
        assert img.read_bytes() == b'PNG'


def test_parse_chapters_invalid():
    for bad in ('abc', '1-'):
        with pytest.raises(cli.EpubError, match='--chapters 格式不对'):
            cli.parse_chapters(bad, 5)


def test_chapters_option_prescans_whole_book(env, monkeypatch, capsys):
    tmp_path, epub = env
    llm = FakeLLM(responder)
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: llm)
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '2']) == 0
    names = [c[1] for c in llm.calls if c[2] == 'NamesOut']
    assert names and 'London' in names[0]                       # 第 1 章才出现的专名也进了预扫
    book = Book.load(out / 'book.json')
    assert [c.id for c in book.chapters] == ['c2']
    assert 'London' in book.glossary
    assert '预估：1 章 / 1 段' in capsys.readouterr().err


def test_slug_falls_back_for_non_ascii_filename(env, monkeypatch, tmp_path):
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    epub = make_epub(tmp_path / '傲慢与偏见.epub', {'text.xhtml': BODY},
                     [('Chapter I', 'text.xhtml#ch1')], title='Pride and Prejudice')
    out = tmp_path / 'o1'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes']) == 0
    assert Book.load(out / 'book.json').slug == 'pride-and-prejudice'


def test_slug_falls_back_to_path_hash(env, monkeypatch, tmp_path):
    import hashlib
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    epub = make_epub(tmp_path / '傲慢与偏见.epub', {'text.xhtml': BODY},
                     [('Chapter I', 'text.xhtml#ch1')], title='傲慢与偏见')
    out = tmp_path / 'o2'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes']) == 0
    h = hashlib.sha1(str(epub.resolve()).encode()).hexdigest()[:8]
    assert Book.load(out / 'book.json').slug == f'book-{h}'


@pytest.mark.parametrize('content', ['{not json', '{"chapters": 3}', '\xff'])
def test_render_invalid_book_json_is_friendly(tmp_path, capsys, content):
    p = tmp_path / 'book.json'
    p.write_bytes(content.encode('latin-1') if content == '\xff' else content.encode())
    assert cli.main(['render', str(p)]) == 1
    err = capsys.readouterr().err
    assert '错误：book.json 无法读取：' in err and 'Traceback' not in err


def test_translate_missing_spine_item_is_friendly(env, tmp_path, capsys):
    import zipfile
    src = make_epub(tmp_path / 'a.epub', {'a.xhtml': '<p>Hi there.</p>', 'b.xhtml': '<p>Gone.</p>'}, [])
    dst = tmp_path / 'b.epub'
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, 'w') as zo:
        for info in zi.infolist():
            if info.filename != 'OEBPS/b.xhtml':
                zo.writestr(info, zi.read(info))
    assert cli.main(['translate', str(dst), '--dry-run']) == 1
    err = capsys.readouterr().err
    assert '错误：' in err and 'Traceback' not in err


def test_dry_run_lists_chapters(env, monkeypatch, capsys):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda *a: (_ for _ in ()).throw(AssertionError('不该调用大模型')))
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    err = capsys.readouterr().err
    assert '  1. Chapter I' in err and '  2. Chapter II' in err


def test_fetch_dict_also_fetches_phrase_list(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'd'))
    monkeypatch.setattr(cli, 'fetch', lambda d: calls.append(('ecdict', d)))
    monkeypatch.setattr(cli, 'fetch_list', lambda d: calls.append(('phrases', d)))
    assert cli.main(['fetch-dict']) == 0
    assert calls == [('ecdict', tmp_path / 'd'), ('phrases', tmp_path / 'd')]


def test_translate_uses_phrase_list_and_unifies_levels(env, monkeypatch, capsys):
    tmp_path, epub = env
    (tmp_path / 'data' / 'phrase-list.tsv').write_text('1352\tput down\t8733\n', encoding='utf-8')

    def resp(tier, content, schema, use_cache):
        if schema is not BatchOut:
            return responder(tier, content, schema, use_cache)
        return BatchOut(paras=[ParaOut(id=i, zh=ZH, notes=[NoteOut(text='putting down', lemma='put down', kind='phrase',
                                                                   gloss='放下', level=5)])
                               for i in IDS.findall(content)])
    llm = FakeLLM(resp)
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: llm)
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes']) == 0
    prompts = [c[1] for c in llm.calls if c[2] == 'BatchOut']
    assert any('候选短语：putting down（put down）' in x for x in prompts)
    note = Book.load(out / 'book.json').chapters[0].paras[1].notes[0]
    assert (note.lemma, note.level) == ('put down', 0)              # 词表名次 1352 → 基础，不用 AI 给的 5
    assert '没有短语表' not in capsys.readouterr().err


def test_cefrj_hint_and_fetch_dict(env, monkeypatch, capsys):
    from helpers import CEFRJ_CSV
    tmp_path, epub = env
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '没有 CEFR-J 词表' in capsys.readouterr().err                   # 没有也照样能跑，只提示
    (tmp_path / 'data' / 'cefrj.csv').write_text(CEFRJ_CSV, encoding='utf-8')
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert 'CEFR-J' not in capsys.readouterr().err
    calls = []
    for name in ('fetch', 'fetch_list', 'fetch_cefrj'):
        monkeypatch.setattr(cli, name, lambda d, name=name: calls.append(name))
    assert cli.main(['fetch-dict']) == 0 and calls == ['fetch', 'fetch_list', 'fetch_cefrj']


def test_translate_without_phrase_list_hints(env, monkeypatch, capsys):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    assert cli.main(['translate', str(epub), '-o', str(tmp_path / 'o'), '--yes']) == 0
    err = capsys.readouterr().err
    assert '没有短语表' in err and 'fetch-dict' in err


def test_dry_run_reports_skipped_docs(env, capsys):
    tmp_path, _ = env
    epub = make_epub(tmp_path / 'x.epub', {'text.xhtml': BODY, '66_BM.xhtml': '<p>Buy our other books.</p>'},
                     [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')])
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '  跳过 66_BM.xhtml：名称（bm）' in capsys.readouterr().err


def test_dry_run_shows_subtitle(env, capsys):
    tmp_path, _ = env
    body = '<p>Day 6</p><p><em>A Beautiful Dream • Our Flat is Gone</em></p><p>I had a wonderful dream.</p>'
    epub = make_epub(tmp_path / 'x.epub', {'d6.xhtml': body}, [('Day 6', 'd6.xhtml')])
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '  1. Day 6（副标题：A Beautiful Dream • Our Flat is Gone）　I had a wonderful dream.' in capsys.readouterr().err


def test_dry_run_counts_footnotes(env, capsys):
    tmp_path, _ = env
    d1 = ('<p>Day 1</p><p>Kharkiv<sup><a id="r1" href="n.xhtml#n1">1</a></sup> is big'
          '<sup><a href="n.xhtml#gone">2</a></sup>.</p>')
    notes = '<p>Notes</p><p id="n1"><a href="d1.xhtml#r1">1</a>. A city.</p>'
    epub = make_epub(tmp_path / 'x.epub', {'d1.xhtml': d1, 'n.xhtml': notes}, [('Day 1', 'd1.xhtml'), ('Notes', 'n.xhtml')])
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '  脚注引用 2 处（其中 1 处找不到注释）、注释 1 条' in capsys.readouterr().err


def test_legacy_dictionary_hint(env, capsys):
    from helpers import write_legacy_db
    tmp_path, epub = env
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    assert '词库是旧版' not in capsys.readouterr().err
    db = tmp_path / 'data' / 'ecdict.db'
    db.unlink()
    write_legacy_db(db)
    assert cli.main(['translate', str(epub), '--dry-run']) == 0           # 旧库照样能跑
    err = capsys.readouterr().err
    assert '提示：词库是旧版' in err and 'python -m readbuddy fetch-dict' in err and '预估：' in err


def test_dry_run_estimate_shows_range_and_light_model(env, monkeypatch, capsys):
    tmp_path, epub = env
    for k in ('READBUDDY_LLM_PROVIDER', 'READBUDDY_LLM_MODEL_HEAVY', 'READBUDDY_LLM_MODEL_LIGHT'):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(['translate', str(epub), '--dry-run']) == 0
    line = next(x for x in capsys.readouterr().err.splitlines() if x.startswith('预估：'))
    assert re.search(r'约 \$\d+\.\d\d~\$\d+\.\d\d$', line)
    assert '术语表和章节标题用 claude-haiku-5-5，2 次' in line          # 1 批专名候选 + 1 次标题


def test_print_estimate_notes_unpriced_light_model(capsys):
    from readbuddy.cost import estimate
    from readbuddy.llm import LLMSettings
    from readbuddy.model import Chapter, Para
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='a' * 4000)])])
    cli.print_estimate(estimate(book, LLMSettings(model_heavy='claude-sonnet-5-5', model_light='no-such-model')))
    assert capsys.readouterr().err.rstrip().endswith('（不含轻量模型）')
    cli.print_estimate(estimate(book, LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5')))
    assert '不含轻量模型' not in capsys.readouterr().err


def test_render_relevels_words(env, monkeypatch):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '1']) == 0
    book = Book.load(out / 'book.json')
    book.chapters[0].paras[0].notes[0].level = 7                     # 按旧规则定的等级
    book.save(out / 'book.json')
    assert cli.main(['render', str(out / 'book.json')]) == 0
    assert 'data-n="c1-p1-n0" data-lv="4"' in (out / 'c1.html').read_text('utf-8')   # 重新生成时按现在的规则重算


def test_render_without_dictionary_still_renders(env, monkeypatch, capsys):
    tmp_path, epub = env
    monkeypatch.setattr(cli, 'make_llm', lambda settings, cache_dir: FakeLLM(responder))
    out = tmp_path / 'out'
    assert cli.main(['translate', str(epub), '-o', str(out), '--yes', '--chapters', '1']) == 0
    monkeypatch.setenv('READBUDDY_DATA', str(tmp_path / 'empty'))
    (out / 'c1.html').unlink()
    assert cli.main(['render', str(out / 'book.json')]) == 0
    assert (out / 'c1.html').exists() and '没有词库' in capsys.readouterr().err
