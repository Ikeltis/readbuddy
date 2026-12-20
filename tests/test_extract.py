from helpers import make_epub

from readbuddy.epub import Epub
from readbuddy.extract import extract


def test_split_by_toc_anchors_and_skip_boilerplate(tmp_path):
    body = ('<section id="pg-header"><p>Project Gutenberg license blah.</p></section>'
            '<h2 id="ch1">CHAPTER I.</h2><p>It is a truth universally acknowledged.</p><p>However little known.</p>'
            '<h2 id="ch2">CHAPTER II.</h2><p>Mr. Bennet was among the earliest.</p>')
    p = make_epub(tmp_path / 'b.epub', {'text.xhtml': body},
                  [('Chapter I', 'text.xhtml#ch1'), ('Chapter II', 'text.xhtml#ch2')])
    book, images = extract(Epub.load(p))
    assert [c.title for c in book.chapters] == ['Chapter I', 'Chapter II']
    assert [c.id for c in book.chapters] == ['c1', 'c2']
    assert [x.en for x in book.chapters[0].paras] == ['It is a truth universally acknowledged.', 'However little known.']
    assert book.chapters[1].paras[0].id == 'c2-p1'
    assert images == {}


def test_front_matter_dropped_doc_level_toc(tmp_path):
    docs = {'title.xhtml': '<h1>Pride</h1><p>by Jane Austen</p>',
            'c1.xhtml': '<h1>Chapter 1</h1><p>Para one.</p>',
            'c2.xhtml': '<h1>Chapter 2</h1><p>Para two.</p>'}
    p = make_epub(tmp_path / 'b.epub', docs, [('Chapter 1', 'c1.xhtml'), ('Chapter 2', 'c2.xhtml')])
    book, _ = extract(Epub.load(p))
    assert [(c.title, [x.en for x in c.paras]) for c in book.chapters] == [
        ('Chapter 1', ['Para one.']), ('Chapter 2', ['Para two.'])]


def test_images_noterefs_footnotes_nested(tmp_path):
    body = ('<h1>One</h1><p><img src="img/a.png" alt=""/></p>'
            '<p>Text <a epub:type="noteref" href="#n1">1</a> here.</p>'
            '<aside epub:type="footnote" id="n1"><p>Note.</p></aside>'
            '<div><p>Nested <i>para</i>.</p></div><p>* * *</p>')
    p = make_epub(tmp_path / 'b.epub', {'c1.xhtml': body}, [('One', 'c1.xhtml')], images={'img/a.png': b'PNG'})
    book, images = extract(Epub.load(p))
    paras = book.chapters[0].paras
    assert [(x.id, x.kind) for x in paras] == [('c1-p1', 'image'), ('c1-p2', 'text'), ('c1-p3', 'text')]
    assert paras[0].src == 'images/a.png' and images == {'images/a.png': b'PNG'}
    assert paras[1].en == 'Text here.' and paras[2].en == 'Nested para.'


def test_no_toc_falls_back_to_documents(tmp_path):
    docs = {'a.xhtml': '<h2>The Start</h2><p>Alpha.</p>', 'b.xhtml': '<p>Beta.</p>'}
    book, _ = extract(Epub.load(make_epub(tmp_path / 'b.epub', docs, [])))
    assert [c.title for c in book.chapters] == ['The Start', 'Part 2']
    assert book.title == 'Test Book' and book.author == 'Jane Doe'
