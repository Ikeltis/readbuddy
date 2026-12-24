# 长难句判定实验里比较过的各个 Jev 问法（原样摘自实验脚本，结果见 2026-12-21-long-sentence-judging.md）。
# 依赖的 lib、rubric 和测试集没有保留，不能直接运行。
import sys, json
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, '/exp')
from lib import jev, claude, total_cost
from rubric import RUBRIC

ts = json.load(open('/exp/testset.json'))

W0 = {'type': 'noul', 'instructions': "Would a Chinese reader at CET-6 level struggle to parse this sentence's grammatical structure on first reading? Sentences that are merely long but flat (lists, chains of 'and') or casual dialogue do not count."}
L0 = {'type': 'score', 'instructions': "How hard is this sentence's grammar structure for a Chinese learner?",
      'criteria': ['CET-4', 'CET-6', 'postgraduate exam', 'IELTS/TOEFL', 'GRE/advanced']}

W1 = {'type': 'noul',
      'instructions': {
          'task': 'Decide whether a native Chinese reader at CET-6 level would fail to parse the GRAMMATICAL STRUCTURE of this English sentence on first reading, so that a structural breakdown is genuinely needed. Judge structure only, not vocabulary or length. Be strict: most sentences, even long ones, do not need it.',
          'counts_as_hard': ['inversion (However + adj ... may be; Never/Hardly/Not until/Only after ... + auxiliary + subject; Had/Were/Should + subject)',
                             'long or delayed subject, or subject separated from its verb by insertions',
                             'clauses nested two or more levels deep where it is unclear what attaches to what',
                             'ellipsis, fronting or unusual word order; archaic literary syntax'],
          'does_not_count': ['merely long but flat: lists, chains of and/but, one event after another',
                             'casual dialogue or speech, even if long',
                             'one or two ordinary clauses (that/when/because/who/if) that read left to right'],
          'examples_true': ['Not until the last guest had gone did she allow herself to sit down.',
                            'The reasons which the committee, after months of deliberation, finally gave for rejecting the plan were never made public.',
                            'Whatever doubts he may once have entertained of her sincerity, they were dispelled by a letter which arrived the next morning.'],
          'examples_false': ['We packed bread, cheese, apples and water, and then we walked to the river, swam for an hour and came home tired.',
                             '“Oh, my dear, you must come at once, for everyone is asking about you and I cannot keep them waiting,” she cried.',
                             'When we got to the station, the train had already left, so we waited for the next one, which came an hour later.']},
      'criteria': {'true': 'The structure would trip up a CET-6 reader: they would lose track of the subject, main verb or clause attachment and need to stop and analyse.',
                   'false': 'A CET-6 reader can follow the structure left to right on first reading (flat, list-like, conversational, or only ordinary clauses), even if the sentence is long.'}}

L2 = {'type': 'score',
      'instructions': 'Rate the difficulty of this sentence\'s GRAMMATICAL STRUCTURE (not vocabulary, not length alone) for a Chinese learner of English, by the exam level whose reading passages typically contain sentences this hard.',
      'criteria': ['CET-4: simple or compound sentences, at most one ordinary subordinate clause; flat lists and dialogue',
                   'CET-6: two or three ordinary clauses (relative, object, adverbial), participle phrases, passives; linear and readable on first pass',
                   'Postgraduate exam (考研): classic long difficult sentence: nested clauses, insertions between subject and verb, long subjects, common inversion; the reader must stop and analyse',
                   'IELTS/TOEFL: dense academic or literary sentence combining several devices (inversion plus nested clauses plus insertions), long-distance dependencies',
                   'GRE: highly compressed, multiple embeddings, ellipsis, rare constructions; meaning hinges on subtle logic']}

C4 = {'type': 'choice',
      'instructions': 'Which description best fits the grammatical structure of this sentence, from the point of view of a CET-6 level Chinese reader?',
      'criteria': {'short_simple': 'short or ordinary sentence with at most one simple clause',
                   'long_flat': 'long but flat: lists, chains of and/but, a sequence of events, readable left to right',
                   'dialogue': 'casual dialogue or speech',
                   'ordinary_complex': 'a few ordinary subordinate clauses that still read left to right without trouble',
                   'hard_structure': 'genuinely hard structure: inversion, delayed or separated subject, deep nesting, ellipsis, unusual word order; the reader must stop and analyse'}}

TAG_EN = {'让步倒装': 'concessive inversion', '否定倒装': 'negative inversion', '虚拟倒装': 'subjunctive inversion',
          '强调句': 'cleft sentence', '独立主格': 'absolute construction', '前置分词状语': 'fronted participle phrase',
          '长主语': 'long subject', '插入语隔断': 'insertion between subject and verb', '多层嵌套': 'nested clauses',
          '比较结构': 'comparative construction', 'so/such…that 结果状语': 'so/such ... that result clause'}

VARIANTS = {
    'V0': lambda o: (o['text'], {'worth': W0, 'level': L0}),
    'V1': lambda o: (o['text'], {'worth': W1}),
    'V2': lambda o: (o['text'], {'level': L2}),
    'V12': lambda o: (o['text'], {'worth': W1, 'level': L2}),
    'V3': lambda o: ({'sentence': o['text'],
                      'parser_metrics': {'words': o['words'], 'clauses': o['clauses'], 'max_clause_nesting': o['depth'],
                                         'main_subject_words': o['subj'], 'words_between_subject_and_verb': o['gap'],
                                         'coordination_ratio': o['coord']},
                      'parser_structure_tags': [TAG_EN[t] for t in o['tags']],
                      'note': 'metrics and tags come from an automatic parser and may be wrong'},
                     {'worth': W1, 'level': L2}),
    'V4': lambda o: (o['text'], {'kind': C4}),
}

def run_jev(name, rep):
    f = VARIANTS[name]
    def one(o):
        st, q = f(o)
        return o['id'], jev(st, q, nocache_rep=rep)
    with ThreadPoolExecutor(4) as ex:
        return dict(ex.map(one, ts))

SHORT = RUBRIC.replace('reason: one short Chinese phrase (≤25 汉字) naming the decisive structural point.\n\n', '').replace(
    '{"id": "S01", "worth": true, "level": 4, "reason": "..."}', '{"id": "S01", "worth": true, "level": 4}')

def run_claude(model, effort, rep=0):
    out, usage = {}, []
    for i in range(0, len(ts), 8):
        batch = ts[i:i + 8]
        user = 'Sentences:\n' + '\n'.join(f'{o["id"]}: {o["text"]}' for o in batch)
        r = claude(model, SHORT, user, effort=effort, max_tokens=8000, rep=rep)
        t = r['text']; t = t[t.index('['): t.rindex(']') + 1]
        out.update({x['id']: x for x in json.loads(t)})
        usage.append((r['in'], r['out']))
    return out, usage

if __name__ == '__main__':
    res = {}
    for name in VARIANTS:
        for rep in (0, 1):
            res[f'{name}#{rep}'] = run_jev(name, rep)
        print(name, 'done', round(total_cost(), 4), flush=True)
    json.dump(res, open('/exp/jev_res.json', 'w'), ensure_ascii=False)
    cl = {}
    for model, effort in (('claude-haiku-5-5', 'low'), ('claude-sonnet-5-5', 'low')):
        cl[model] = run_claude(model, effort)
        print(model, 'done', round(total_cost(), 4), flush=True)
    json.dump(cl, open('/exp/claude_res.json', 'w'), ensure_ascii=False)
