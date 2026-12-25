"""后台任务队列：分析、翻译、暂停和继续、出错、重启后中断、工作线程能停下。"""
import threading
import time

import pytest
from helpers import WEB_BODY, WEB_TOC, FakeLLM, make_epub, web_responder

from readbuddy.llm import LLMError, LLMSettings
from readbuddy.model import Book
from readbuddy.translate import BatchOut
from readbuddy.web.jobs import JobQueue
from readbuddy.web.store import Store

SETTINGS = LLMSettings(model_heavy='claude-sonnet-5-5', model_light='claude-haiku-5-5', max_workers=1)


@pytest.fixture
def env(tmp_path, dic_path):
    data = tmp_path / 'data'
    data.mkdir()
    (data / 'ecdict.db').write_bytes(dic_path.read_bytes())
    store = Store(data)
    src = make_epub(tmp_path / 'b.epub', {'text.xhtml': WEB_BODY}, WEB_TOC, title='Test Book')
    tmp = store.root / '.upload.part'
    tmp.write_bytes(src.read_bytes())
    bid = store.create(tmp, 'b.epub')['id']
    llms = []

    def factory(settings, cache_dir):
        llm = FakeLLM(env.responder)
        llm.usage.calls, llm.usage.cost = 3, 0.25                        # 假装花了钱：看累计用量
        llms.append(llm)
        return llm

    class Env:
        pass
    env = Env()
    env.data, env.store, env.bid, env.llms, env.responder = data, store, bid, llms, web_responder
    env.q = JobQueue(store, data, llm_factory=factory, settings_factory=lambda: SETTINGS, start=False)
    return env


def _analyzed(env):
    env.q.submit_analyze(env.bid)
    env.q.run_pending()
    return env.store.read_meta(env.bid)


def test_analyze_writes_preview(env):
    assert env.store.read_meta(env.bid)['status'] == 'preparing'
    meta = _analyzed(env)
    assert meta['status'] == 'ready' and meta['total'] == 3
    pv = env.store.read_preview(env.bid)
    assert [c['id'] for c in pv['chapters']] == ['c1', 'c2', 'c3'] and pv['estimate']['cost_usd'] is not None
    assert env.llms == []                                         # 分析不调用大模型


def test_translate_done_with_usage_and_progress(env):
    _analyzed(env)
    env.q.submit_translate(env.bid, ['c1', 'c3'])
    assert env.store.read_meta(env.bid)['status'] == 'queued' and env.q.position(env.bid) == 1
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'done' and meta['chapters'] == [] and meta['done'] == {'c1': 0, 'c3': 0}
    assert meta['usage'] == {'calls': 3, 'input_tokens': 0, 'output_tokens': 0, 'cost': 0.25}
    assert meta['progress']['stage'] == 'render' and 'usage' in meta['progress']
    assert [c.id for c in Book.load(env.store.path(env.bid, 'book.json')).chapters] == ['c1', 'c3']
    assert (env.store.site_dir(env.bid) / 'c3.html').exists()


def test_pause_then_resume(env):
    _analyzed(env)

    def pausing(tier, content, schema, use_cache):
        if schema is BatchOut and env.q.pause(env.bid) != 'stopping':
            raise AssertionError('正在翻译的任务应该返回 stopping')
        return web_responder(tier, content, schema, use_cache)
    env.responder = pausing
    env.q.submit_translate(env.bid, ['c1', 'c2', 'c3'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'paused' and meta['chapters'] == ['c2', 'c3'] and meta['done'] == {'c1': 0}
    env.responder = web_responder
    assert env.q.resume(env.bid)
    assert env.store.read_meta(env.bid)['status'] == 'queued'
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'done' and set(meta['done']) == {'c1', 'c2', 'c3'}
    assert not env.q.resume(env.bid)                              # 已完成的书没有可继续的


def test_pause_queued_job_cancels_it(env):
    _analyzed(env)
    env.q.submit_translate(env.bid, ['c1'])
    assert env.q.pause(env.bid) == 'paused' and not env.q.busy(env.bid)
    assert env.store.read_meta(env.bid)['status'] == 'paused'
    env.q.run_pending()
    assert env.llms == []
    assert env.q.pause(env.bid) == 'idle'


def test_llm_error_sets_error_and_can_retry(env):
    _analyzed(env)
    env.responder = lambda *a: LLMError('401 令牌无效')
    env.q.submit_translate(env.bid, ['c1'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'error' and '401 令牌无效' in meta['message'] and meta['chapters'] == ['c1']
    env.responder = web_responder
    assert env.q.resume(env.bid)
    env.q.run_pending()
    assert env.store.read_meta(env.bid)['status'] == 'done'


def test_pending_paragraphs_count_as_done(env):
    _analyzed(env)
    env.responder = lambda t, c, s, u: None if s is BatchOut else web_responder(t, c, s, u)
    env.q.submit_translate(env.bid, ['c2'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'done' and meta['done'] == {'c2': 1} and '1 段' in meta['message']


def test_broken_source_reports_error(env):
    env.store.path(env.bid, 'source.epub').write_bytes(b'not a zip')
    env.q.submit_analyze(env.bid)
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'error' and meta['message'].startswith('无法读取这本书：')


def test_resume_interrupted_analysis(env):
    env.store.mark_interrupted()
    assert env.store.read_meta(env.bid)['status'] == 'interrupted'
    assert env.q.resume(env.bid)
    env.q.run_pending()
    assert env.store.read_meta(env.bid)['status'] == 'ready'


def test_rebuild_dict(env, monkeypatch):
    import readbuddy.web.jobs as jobs
    calls = []
    monkeypatch.setattr(jobs, 'fetch', lambda d: calls.append('ecdict'))
    monkeypatch.setattr(jobs, 'fetch_list', lambda d: calls.append('phrases'))
    monkeypatch.setattr(jobs, 'fetch_cefrj', lambda d: calls.append('cefrj'))
    assert env.q.submit_rebuild_dict() and not env.q.submit_rebuild_dict()
    assert env.q.dict_status['state'] == 'queued'
    env.q.run_pending()
    assert calls == ['ecdict', 'phrases', 'cefrj'] and env.q.dict_status['state'] == 'done'
    monkeypatch.setattr(jobs, 'fetch', lambda d: (_ for _ in ()).throw(RuntimeError('下载 ECDICT 失败')))
    env.q.submit_rebuild_dict()
    env.q.run_pending()
    assert env.q.dict_status == {'state': 'error', 'message': '下载 ECDICT 失败'}


def test_worker_thread_runs_and_stops(env):
    env.q.start()
    try:
        env.q.submit_analyze(env.bid)
        for _ in range(300):
            if env.store.read_meta(env.bid)['status'] == 'ready':
                break
            time.sleep(0.05)
        assert env.store.read_meta(env.bid)['status'] == 'ready'
    finally:
        env.q.close()
    assert env.q._lanes['main'].thread is None


def test_book_deleted_mid_job_does_not_crash(env):
    _analyzed(env)

    def deleting(tier, content, schema, use_cache):
        if schema is BatchOut:
            env.store.delete(env.bid)
        return web_responder(tier, content, schema, use_cache)
    env.responder = deleting
    env.q.submit_translate(env.bid, ['c1'])
    env.q.run_pending()                                           # 不抛异常
    assert not env.q.busy(env.bid)
    assert not env.store.path(env.bid).exists()                   # pipeline 可能重建 site/，任务结束后要清掉


def test_keyerror_with_book_present_is_generic_failure(env, capsys):
    _analyzed(env)
    env.responder = lambda *a: KeyError('boom')
    env.q.submit_translate(env.bid, ['c1'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'error' and meta['message'].startswith('处理失败：KeyError')
    assert 'Traceback' in capsys.readouterr().err


def test_double_resume_enqueues_one_job(env):
    env.store.mark_interrupted()
    assert env.q.resume(env.bid) and not env.q.resume(env.bid)
    assert len(env.q._lanes['main'].queue) == 1


def test_submit_refuses_busy_book(env):
    assert env.q.submit_analyze(env.bid) and not env.q.submit_analyze(env.bid)
    assert not env.q.submit_translate(env.bid, ['c1'])
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'preparing' and meta['kind'] == 'analyze' and len(env.q._lanes['main'].queue) == 1


def test_worker_survives_unexpected_exception(env, monkeypatch):
    def boom(job):
        raise RuntimeError('意外')
    monkeypatch.setattr(env.q, '_analyze', boom)
    env.q.start()
    try:
        env.q.submit_analyze(env.bid)
        for _ in range(200):
            if env.store.read_meta(env.bid)['status'] == 'error':
                break
            time.sleep(0.05)
        assert env.store.read_meta(env.bid)['status'] == 'error'
        assert env.q._lanes['main'].thread.is_alive()
    finally:
        env.q.close()


def test_pause_analyze_job_is_idle(env):
    seen = []
    orig = env.q._analyze

    def spy(job):
        seen.append(env.q.pause(env.bid))
        orig(job)
    env.q._analyze = spy
    env.q.submit_analyze(env.bid)
    env.q.run_pending()
    assert seen == ['idle'] and env.store.read_meta(env.bid)['status'] == 'ready'


def test_close_during_translate_pauses_and_blocks_new_jobs(env):
    _analyzed(env)
    started, release = threading.Event(), threading.Event()

    def blocking(tier, content, schema, use_cache):
        if schema is BatchOut:
            started.set()
            release.wait(10)
        return web_responder(tier, content, schema, use_cache)
    env.responder = blocking
    env.q.start()
    thread = env.q._lanes['main'].thread
    env.q.submit_translate(env.bid, ['c1', 'c2', 'c3'])
    assert started.wait(10)
    env.q.close(timeout=0.1)                                      # 超时：线程还在跑，不能丢掉引用
    assert env.q._lanes['main'].thread is thread and thread.is_alive()
    env.q.start()
    assert env.q._lanes['main'].thread is thread                                # 不会起第二个工作线程
    release.set()
    env.q.close(timeout=10)
    assert env.q._lanes['main'].thread is None and not thread.is_alive()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'paused' and meta['chapters'] == ['c2', 'c3']
    assert not env.q.submit_analyze(env.bid)                      # 关闭后不再收新任务
    assert env.q.submit_rebuild_dict() is False


def test_missing_or_broken_dictionary_says_rebuild(env):
    for broken in (None, b'not a sqlite database' * 100):
        db = env.data / 'ecdict.db'
        db.unlink(missing_ok=True)
        if broken is not None:
            db.write_bytes(broken)
        env.q.submit_analyze(env.bid)
        env.q.run_pending()
        meta = env.store.read_meta(env.bid)
        assert meta['status'] == 'error' and meta['message'] == '还没有词库：请在「设置」里点「重建词库」'


def test_delete_if_idle(env):
    assert env.q.submit_analyze(env.bid)
    assert env.q.delete_if_idle(env.bid, env.store) is False and env.store.exists(env.bid)
    env.q.run_pending()
    env.store.update(env.bid, status='running')                  # 状态还是 BUSY（如重启前）：也不删
    assert env.q.delete_if_idle(env.bid, env.store) is False
    env.store.update(env.bid, status='ready')
    assert env.q.delete_if_idle(env.bid, env.store) is True and not env.store.exists(env.bid)
    with pytest.raises(KeyError):
        env.q.delete_if_idle(env.bid, env.store)


def test_llm_error_mid_job_keeps_finished_chapters(env):
    _analyzed(env)
    seen = []

    def second_fails(tier, content, schema, use_cache):
        if schema is BatchOut:
            seen.append(1)
            if len(seen) == 2:
                return LLMError('502 网关错误')
        return web_responder(tier, content, schema, use_cache)
    env.responder = second_fails
    env.q.submit_translate(env.bid, ['c1', 'c2'])
    env.q.run_pending()
    meta = env.store.read_meta(env.bid)
    assert meta['status'] == 'error' and '502' in meta['message']
    assert [c.id for c in Book.load(env.store.path(env.bid, 'book.json')).chapters] == ['c1']
    assert (env.store.site_dir(env.bid) / 'c1.html').exists() and meta['done'] == {'c1': 0}
