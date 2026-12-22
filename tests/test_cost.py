from readbuddy.cost import estimate
from readbuddy.llm import LLMSettings
from readbuddy.model import Book, Chapter, Para


def _book():
    return Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='a' * 4000),
                                                                       Para(id='c1-p2', kind='image', src='x')])])


def test_estimate():
    e = estimate(_book(), LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5'),
                 names=120, titles=10)
    assert e['chars'] == 4000 and e['paragraphs'] == 1 and e['batches'] == 1
    assert e['light_calls'] == 2 and e['model_light'] == 'claude-haiku-5-5'      # 术语表 1 批 + 标题 1 次
    heavy_in, heavy_out = 4 * (1310 + 580), 4 * (2080 + 210)                     # 每千字符：正文 + 熟词僻义候选
    light_in, light_out = 120 * 37 + 10 * 12 + 2 * 1200, 120 * 59 + 10 * 15
    assert e['input_tokens'] == heavy_in + 2200 + light_in                      # 一批：系统提示写一次缓存
    assert e['output_tokens'] == heavy_out + light_out
    cost = ((heavy_in + 2200 * 1.25) * 2.0 + heavy_out * 10.0 + light_in * 0.10 + light_out * 0.50) / 1e6
    assert e['cost_usd'] == round(cost, 2) == 0.12
    assert (e['cost_low'], e['cost_high']) == (round(cost * 0.7, 2), round(cost * 1.3, 2)) == (0.08, 0.15)


def test_estimate_cache_reads_and_unknown_prices():
    paras = [Para(id=f'c1-p{i}', en='b' * 1500) for i in range(4)]                 # 每批最多 1800 字符 → 4 批
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=paras)])
    e = estimate(book, LLMSettings(model_heavy='claude-sonnet-5-5', model_light='no-such-model'))
    assert e['batches'] == 4 and e['light_calls'] == 0
    assert e['input_tokens'] == int(6 * (1310 + 580)) + 4 * 2200                 # 1 次写缓存 + 3 次读缓存
    assert e['cost_usd'] is not None                                             # 轻量模型没价目：按 0 计
    none = estimate(book, LLMSettings(provider='openai', model_heavy='deepseek-x'))
    assert none['cost_usd'] is None and none['cost_low'] is None and none['cost_high'] is None


def test_estimate_flags_unpriced_light_model():
    assert estimate(_book(), LLMSettings(model_heavy='claude-sonnet-5-5', model_light='no-such-model'))['light_priced'] is False
    assert estimate(_book(), LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5'))['light_priced']


def test_estimate_exact_cost_for_summing():
    e = estimate(_book(), LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5'))
    assert e['cost_exact'] == round(e['cost_exact'], 6) and abs(e['cost_exact'] - e['cost_usd']) < 0.005
    assert estimate(_book(), LLMSettings(provider='openai', model_heavy='x'))['cost_exact'] is None


def test_estimate_long_main_model():
    from readbuddy.cost import estimate_long
    e = estimate_long([8, 2], LLMSettings(model_heavy='claude-sonnet-5-5'))
    # 2 批；输入 10×330 + 2×1100 = 5500；输出 10×(0.3×1200 + 0.7×40) = 3880；sonnet $2/$10 每百万
    assert (e['cands'], e['batches'], e['input_tokens'], e['output_tokens'], e['jev_tokens']) == (10, 2, 5500, 3880, 0)
    assert e['cost_exact'] == round((5500 * 2 + 3880 * 10) / 1e6, 6) and not e['jev']
    assert e['cost_low'] == round(e['cost_exact'] * 0.7, 2) and e['cost_high'] == round(e['cost_exact'] * 1.3, 2)


def test_estimate_long_with_jev():
    from readbuddy.cost import estimate_long
    e = estimate_long([8, 2], LLMSettings(model_heavy='claude-sonnet-5-5'), jev=True)
    # 判定：10 句 × 580 token × $0.042；讲解：3 句（30%）、2 批：输入 3×330 + 2×1100、输出 3×1200
    assert (e['batches'], e['input_tokens'], e['output_tokens'], e['jev_tokens']) == (2, 3190, 3600, 5800)
    assert e['cost_exact'] == round((3190 * 2 + 3600 * 10 + 5800 * 0.042) / 1e6, 6) and e['jev']


def test_estimate_long_unpriced_and_counts():
    from readbuddy.cost import estimate_long, long_counts
    from readbuddy.model import LongCand
    assert estimate_long([3], LLMSettings(provider='openai', model_heavy='x'))['cost_usd'] is None
    assert estimate_long([], LLMSettings())['cost_exact'] == 0
    c = LongCand(sent=0, words=40, clauses=0, depth=0, subj=1, gap=0, coord=0.0)
    book = Book(title='T', chapters=[Chapter(id='c1', title='I', paras=[Para(id='c1-p1', en='x', lscand=[c, c]),
                                                                       Para(id='c1-p2', kind='image', src='a')]),
                                     Chapter(id='c2', title='II', paras=[])])
    assert long_counts(book) == [2, 0]
