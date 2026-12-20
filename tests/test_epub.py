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


def test_corrupt_member_is_epuberror(tmp_path):
    p = make_epub(tmp_path / 'a.epub', {'a.xhtml': '<p>Hello world, here is some text.</p>'}, [])
    data = p.read_bytes()
    i = data.index(b'Hello world')
    p.write_bytes(data[:i] + b'J' + data[i + 1:])               # 存储模式：改一个字节 → CRC 校验失败
    with pytest.raises(EpubError, match='EPUB'):
        Epub.load(p)


def test_zlib_error_is_epuberror(tmp_path, monkeypatch):
    import zipfile
    import zlib
    p = make_epub(tmp_path / 'a.epub', {'a.xhtml': '<p>Hi.</p>'}, [])

    def boom(self, *a, **kw):
        raise zlib.error('Error -3 while decompressing data')
    monkeypatch.setattr(zipfile.ZipFile, 'read', boom)
    with pytest.raises(EpubError):
        Epub.load(p)


def test_oserror_message_has_no_path(tmp_path, monkeypatch):
    import zipfile
    missing = tmp_path / 'secret-dir' / 'gone.epub'
    with pytest.raises(EpubError) as ei:
        Epub.load(missing)
    assert str(tmp_path) not in str(ei.value) and 'gone.epub' not in str(ei.value)
    p = make_epub(tmp_path / 'a.epub', {'a.xhtml': '<p>Hi.</p>'}, [])

    def boom(self, *a, **kw):
        raise OSError(5, 'Input/output error', str(tmp_path / 'x.part'))
    monkeypatch.setattr(zipfile.ZipFile, 'read', boom)
    with pytest.raises(EpubError) as ei:
        Epub.load(p)
    assert str(tmp_path) not in str(ei.value)


def test_decompressed_size_limits(tmp_path, monkeypatch):
    import readbuddy.epub as epub_mod
    p = make_epub(tmp_path / 'a.epub', {'a.xhtml': '<p>' + 'Hello world. ' * 200 + '</p>'}, [])
    Epub.load(p)
    monkeypatch.setattr(epub_mod, 'MAX_ENTRY', 1000)
    with pytest.raises(EpubError, match='EPUB 解压后太大'):
        Epub.load(p)
    monkeypatch.setattr(epub_mod, 'MAX_ENTRY', 200 * 1024 * 1024)
    monkeypatch.setattr(epub_mod, 'MAX_TOTAL', 2000)
    with pytest.raises(EpubError, match='EPUB 解压后太大'):
        Epub.load(p)
