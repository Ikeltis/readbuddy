import pytest
from helpers import make_epub

from readbuddy.epub import Epub, EpubError


def test_load_basic(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': '<p>Hi</p>'}, [('One', 'c1.xhtml')],
                  title='Pride', author='Austen')
    ep = Epub.load(p)
    assert ep.title == 'Pride' and ep.author == 'Austen'
    assert [i.path for i in ep.spine()] == ['OEBPS/c1.xhtml']
    assert ep.toc() == [('One', 'OEBPS/c1.xhtml', '')]


def test_toc_fragment(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'text/c1.xhtml': '<p id="x">Hi</p>'}, [('Two', 'text/c1.xhtml#ch%202')])
    assert Epub.load(p).toc() == [('Two', 'OEBPS/text/c1.xhtml', 'ch 2')]


def test_html_entities_survive(tmp_path):
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': '<p>a&nbsp;b &mdash; c &amp; d</p>'}, [])
    root = Epub.load(p).tree('OEBPS/c1.xhtml')
    text = ''.join(root.itertext())
    assert 'a\xa0b — c & d' in text


def test_resolve():
    assert Epub.resolve('OEBPS/text/c1.xhtml', '../img/a%20b.png#x') == 'OEBPS/img/a b.png'


def test_not_zip(tmp_path):
    bad = tmp_path / 'bad.epub'
    bad.write_bytes(b'nope')
    with pytest.raises(EpubError):
        Epub.load(bad)
