from readbuddy.cost import estimate
from readbuddy.llm import LLMSettings
from readbuddy.model import Book, Chapter, Para


def test_estimate():
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='a' * 4000),
                                                                       Para(id='c1-p2', kind='image', src='x')])])
    e = estimate(book, LLMSettings(model_heavy='claude-sonnet-5-5'))
    assert e['chars'] == 4000 and e['paragraphs'] == 1 and e['batches'] == 1
    assert e['output_tokens'] == 2540 and e['cost_usd'] > 0               # 1000 × 2.5 + 1 段 × 40（短语释义）
    assert e['input_tokens'] == 1000 * 1.8 + 150 + 40 + 2100                # 原文 + 每批固定 + 候选短语 + 系统提示
    assert estimate(book, LLMSettings(provider='openai', model_heavy='deepseek-x'))['cost_usd'] is None
