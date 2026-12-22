"""长难句的程序初筛：结构标签（每种至少一个正例、一个反例）、指标、成为候选的条件。"""
import pytest

from readbuddy import sentences as S
from readbuddy.model import Book, Chapter, LongCand, Para
from readbuddy.nlp import analyze, get_nlp

PRIDE = ('However little known the feelings or views of such a man may be on his first entering a neighbourhood, '
         'this truth is so well fixed in the minds of the surrounding families, that he is considered as the '
         'rightful property of some one or other of their daughters.')
FLAT = ('We bought apples, oranges, pears, bananas, grapes, plums, cherries, lemons, limes, melons, peaches, apricots, '
        'figs, dates, nuts, walnuts, almonds, chestnuts, and berries, and then we went home and slept and ate and '
        'talked and laughed and sang and danced all night.')
DIALOGUE = '“My dear Mr. Bennet,” said his lady to him one day, “have you heard that Netherfield Park is let at last?”'


def feats(text: str) -> LongCand:
    return S.features(next(get_nlp()(text).sents), 0)


@pytest.mark.parametrize('tag, yes, no', [
    (S.CONCESSIVE, 'Whatever the reason may be, we must go.', 'However, he did not come.'),
    (S.CONCESSIVE, PRIDE, 'Whatever you want is fine.'),
    (S.NEG_INV, 'Never had she seen such a crowd.', 'Hardly anyone came to the party.'),
    (S.NEG_INV, 'Not only did he lie, but he also stole.', 'Little children play in the park.'),
    (S.NEG_INV, 'Only after the war ended did he return home.', 'Only after the war ended, he returned home.'),
    (S.NEG_INV, 'Only when the guests had gone was she able to rest.', 'Only a few people came to the party.'),
    (S.NEG_INV, 'Only then did I realise the truth.', 'Only then he smiled at her.'),
    (S.SUBJ_INV, 'Had I known the truth, I would have stayed.', 'Had you seen it before?'),
    (S.CLEFT, 'It was John who broke the window.', 'It is clear that he is wrong.'),
    (S.CLEFT, 'It was in London that I first met her.', 'It was such a cold day that we stayed in.'),
    (S.ABSOLUTE, 'The dinner finished, the guests went home.', 'When the dinner finished, the guests went home.'),
    (S.ABSOLUTE, 'He stood by the door, his hands trembling with cold.', 'He went home, tired and hungry.'),
    (S.ABSOLUTE, 'The weather being fine, we went for a walk.', 'Being tired, she went to bed.'),     # being 被标成 AUX
    (S.ABSOLUTE, 'Her sister being ill, Elizabeth walked to Netherfield.', 'The weather was fine, so we went out.'),
    (S.PARTICIPLE, 'Walking along the river, she saw a boat.', 'Walking is good for you.'),
    (S.LONG_SUBJ, 'The old man who had lived in the cottage by the river for many years finally left.', 'The man left.'),
    (S.INTERRUPT, 'The plan, however, failed.', 'My father finally recovered, which was good.'),
    (S.NESTED, 'The man who lives next door to the woman that you met yesterday is my uncle.',
     'The man who lives next door is my uncle.'),
    (S.COMPARE, 'The more you read, the more you learn.', 'He ran as soon as possible.'),
    (S.COMPARE, 'He ran as fast as he could.', 'He ran fast.'),
    (S.SO_THAT, 'He was so tired that he fell asleep.', 'I left early so that I could sleep.'),
])
def test_tag_positive_and_negative(tag, yes, no):
    assert tag in feats(yes).tags
    assert tag not in feats(no).tags


def test_metrics_of_pride_sentence():
    c = feats(PRIDE)
    assert c.words == 48 and c.clauses >= 2 and c.depth >= 2 and c.coord < 0.15
    assert S.CONCESSIVE in c.tags and S.SO_THAT in c.tags
    assert S.is_candidate(c)


def test_flat_list_dialogue_and_short_sentences_are_not_candidates():
    flat = feats(FLAT)
    assert flat.words >= 40 and flat.coord >= S.FLAT_COORD and not S.is_candidate(flat)
    assert not S.is_candidate(feats(DIALOGUE))
    assert not S.is_candidate(feats('Mr. Bennet went home at last.'))


def test_candidate_rules():
    base = dict(sent=0, clauses=0, depth=0, subj=1, gap=1, coord=0.0, tags=[])
    assert S.is_candidate(LongCand(**{**base, 'words': 6, 'tags': [S.NEG_INV]}))           # 强结构：多短都算
    assert not S.is_candidate(LongCand(**{**base, 'words': 6, 'tags': [S.PARTICIPLE]}))     # 弱结构不够
    assert S.is_candidate(LongCand(**{**base, 'words': 20, 'clauses': 2}))
    assert not S.is_candidate(LongCand(**{**base, 'words': 19, 'clauses': 2}))
    assert S.is_candidate(LongCand(**{**base, 'words': 20, 'tags': [S.LONG_SUBJ]}))
    assert S.is_candidate(LongCand(**{**base, 'words': 20, 'tags': [S.INTERRUPT]}))
    assert S.is_candidate(LongCand(**{**base, 'words': 25, 'clauses': 1}))                  # 很长、只有一个从句
    assert not S.is_candidate(LongCand(**{**base, 'words': 24, 'clauses': 1}))
    assert not S.is_candidate(LongCand(**{**base, 'words': 39, 'clauses': 0}))
    assert S.is_candidate(LongCand(**{**base, 'words': 40, 'coord': 0.1}))
    assert not S.is_candidate(LongCand(**{**base, 'words': 40, 'coord': 0.2}))


def test_analyze_fills_lscand_with_sentence_index():
    en = 'She left. ' + PRIDE + ' He laughed.'
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en=en)])])
    analyze(book)
    p = book.chapters[0].paras[0]
    assert [c.sent for c in p.lscand] == [1]
    a, b = p.sents[1]
    assert p.en[a:b] == PRIDE
    assert 'lscand' not in p.model_dump_json()                         # 只在构建时用，不写进 book.json
