# 长难句判定方式对比实验（2026-12-21）

问题：用什么方式判定（a）一句英文值不值得给六级水平的中文读者做结构解析，（b）它的难度等级（2=四级、3=六级、4=考研、5=雅思/托福、6=GRE、7=超纲），才能既准又便宜？原则是「宁缺毋滥」。

**结论先说：** Jev 一次请求问两个问题就够了。worth 沿用现在的朴素说法（V0），level 改成每一级都带结构描述的 score（L2）。判定规则用两者的平均分 `avg = (p + score/4) / 2 ≥ 0.50`，等级用 `2 + round(L2 score)`。和参考标注比，ROC-AUC 0.981；在 0.50 阈值下，10 句明确的难句抓到 9 句，误报 2 句（共 43 句明确否）。两次运行之间没有一句翻转。费用约每 1000 个候选句 $0.024。Sonnet 当判官或当灰区仲裁都更差（误报多），Haiku 不能用。规格 §4.1 现在的规则（`worth ≥ 0.5`、等级 = 2+round(朴素 score)）在 0.5 附近处在刀口上，还漏掉了一句明确的「Only after … did」倒装；朴素 score 定的等级整体偏高约 1 级。

## 1. 测试集

- 59 句。其中 47 句是初筛候选：《傲慢与偏见》正文 Chapter I 的全部 8 句和 Chapter II 的全部 11 句，Chapter III 的 25 句里挑了 11 句；战时日记 7 章（Foreword、生日章、Day 1/3/6、Day 34、第 58 章）挑了 17 句，兼顾不同结构。另有 12 句不是候选：长列举、对话、普通的 20 词以上句子，再加 2 句初筛漏掉的难句（S21、S57，见 §6）。
- 初筛用的是计划 Task 1 的 `sentences.py` 原样代码，在副本里跑，仓库没改动。

## 2. 参考标注（Opus 5.5 代理用户判断）

- 评分细则见 `rubric.py`：worth 的真假各有说明，level 2~7 每一级都有结构描述，另附一句中文理由。effort=medium，59 句一次发完，跑两次：A 按原顺序，B 倒序。
- 自洽度：worth 一致 53/59（90%），A 判 15 句值得、B 判 11 句；level 完全一致 46/59，差 1 级以内 59/59。
- 两次都判值得的算「难」（10 句），两次都判不值得的算「否」（43 句），不一致的算「模糊」（6 句：S01、S06、S07、S10、S15、S40，全是《傲慢与偏见》里的边缘句）。下面的指标默认只用 10+43 句明确的样本；「模糊=正」「模糊=负」两种算法另列一列。
- 日记里只有 1 句「难」（S57，而且初筛没选中它）。这和规格里「预期很少」的判断一致。
- **注意：** 正例只有 10 句，一句就是 10% 的召回率，阈值的结论精度有限。参考是 Opus 代理，不是用户本人的判断。

## 3. 对比的判官

| 代号 | 做法 |
|---|---|
| V0 | 规格 §4.1 原样：worth=noul（朴素一句话），level=score，criteria 只写考试名 |
| V1 | worth=noul，instructions 用对象（任务、算难/不算难的清单、各 3 个自编的正反锚例，不取自测试集），criteria 写 true/false 的描述 |
| V2 | level=score，5 级 criteria 每级都写结构特征（L2）；同时比较原始 score 和概率加权期望 |
| V12 | V1 + L2 放在同一个请求里 |
| V02 | V0 的 worth + L2 放在同一个请求里（**推荐**） |
| V3 | state 用对象：句子 + spaCy 指标 + 结构标签（英文）+「解析器可能出错」的提示；问题同 V12 |
| V4 | choice：short_simple / long_flat / dialogue / ordinary_complex / hard_structure，取 hard_structure 的概率 |
| Sonnet 5.5 / Haiku 5.5 | 和参考同一套细则（去掉理由），每批 8 句，effort=low，只输出 worth+level |

每个 Jev 变体全集跑两遍（分开缓存），用来测确定性。

## 4. 结果

### 4.1 值不值得（worth）

| 信号 | AUC | AUC（模糊=正） | AUC（模糊=负） | 最佳 F1 时：阈值 → TP/FP/FN | 每千句费用 |
|---|---|---|---|---|---|
| V0 p（规格现状） | 0.963 | 0.924 | 0.942 | 0.54 → 9/2/1 | $0.018 |
| V0 score（朴素 level） | 0.930 | 0.905 | 0.908 | 2.35 → 9/6/1 | （同一请求） |
| V1 p（锚例+criteria） | 0.960 | 0.910 | 0.942 | 0.44 → 8/2/2 | $0.034 |
| V2 score（分级描述） | 0.974 | 0.915 | 0.959 | 1.70 → 10/4/0 | $0.022 |
| V2 概率加权期望 | 0.977 | 0.917 | 0.961 | 1.70 → 10/3/0 | （同上） |
| V12 p / score | 0.957 / 0.977 | 0.903 / 0.915 | | | $0.043 |
| V02 p / score | 0.960 / 0.978 | 0.924 / 0.916 | | score 1.71 → 10/3/0 | $0.024 |
| **avg(V02) = (p + s/4)/2** | **0.981** | **0.931** | | 0.518 → 9/1/1 | **$0.024** |
| avg(V0) =（朴素 p+朴素 s/4）/2 | 0.953 | 0.921 | 0.927 | 0.575 → 9/4/1 | $0.018 |
| V3 p / score（state 带指标） | 0.951 / 0.974 | 0.879 / 0.890 | | score 1.88 → 10/2/0 | $0.048 |
| V4 choice 的 hard 概率 | 0.920 | 0.851 | 0.910 | 0.39 → 9/5/1 | $0.020 |
| Sonnet 5.5（二值） | 0.872 | 0.810 | 0.847 | 10/11/0 | $0.55 |
| Haiku 5.5（二值） | 0.692 | 0.598 | 0.699 | 5/5/5 | $0.075 |

常用阈值下的情况（明确难句 10 句，明确否 43 句）：

| 规则 | 抓到 | 误报 | 漏掉 | 模糊句通过 |
|---|---|---|---|---|
| V0 p ≥ 0.5（规格现状） | 9 | 5（S09 S13 S18 S30 S32） | S57（Only after…did 倒装） | 5 |
| V0 p ≥ 0.6 | 4 | 1 | 6 | 0 |
| V1 p ≥ 0.5 | 4 | 1 | 6 | 1 |
| V02 score ≥ 1.7 | 10 | 3（S13 S18 S30） | 无 | 4 |
| avg(V02) ≥ 0.45 | 10 | 5 | 无 | 5 |
| avg(V02) ≥ 0.48 | 9 | 3（S13 S18 S30） | S29 | 4 |
| **avg(V02) ≥ 0.50** | **9** | **2（S18 S30）** | **S29** | **2（S10 S40）** |
| Sonnet | 10 | 11 | 无 | 4 |
| avg(V02) ≥ 0.50，灰区 [0.40, 0.50) 交给 Sonnet | 10 | 8 | 无 | 5（灰区 15 句，约占 25%） |

要点：
- **朴素 noul 的 p 挤在很窄的区间里**：全集 0.09~0.69，明确难句 0.48~0.67，误报也集中在 0.50~0.60，所以 0.5 是刀口。两次运行之间，V0 p 在 0.5 处翻转 3 句。
- **锚例和 criteria 描述（V1）没有提高排序能力**（AUC 0.960 对 0.963），只是把概率整体压低 0.1~0.2，阈值得跟着降到 0.3~0.45。对象形式的 instructions 和 criteria 接口都正常接受。
- **带分级描述的 score（L2）是最好的单一信号**。和 p 取平均能再提高一点（0.981），因为两者错在不同的句子上（p 偏爱短的倒装句 S13，score 偏爱嵌套多的句子）。
- **score 字段本身就等于概率加权期望**（两者算出来的结果完全一样，比如 3.03 对 3.06 这种只差舍入），所以用期望没有额外好处。
- **在 state 里附 spaCy 指标（V3）没有帮助**（worth AUC 0.951），还多花一倍 token。
- **Sonnet 偏宽**：把列举句、对话句（S04 S34 S37 S39 S47 S52 S54）也判成值得，所以拿它当灰区仲裁反而让误报从 2 增加到 8。**Haiku** 漏掉一半难句，不能用。
- 剩下的误报 S18、S30（还有 0.48 阈值下的 S13）在 Opus 那里都是 3 级、属于「可以顺读」的边缘句，不是荒唐的误判。

### 4.2 确定性（同一请求跑两遍）

| 信号 | 平均差 | 最大差 | 完全相同 |
|---|---|---|---|
| V0 p | 0.011 | 0.030 | 13/59 |
| V0 score | 0.048 | 0.160 | 5/59 |
| V02 p / score | 0.009 / 0.032 | 0.04 / 0.14 | |
| avg(V02) | | 0.026 | 阈值 0.50 处 0 句翻转（0.48 处 1 句） |

Jev 基本是确定的，但不是逐位一致，所以缓存仍然有必要。另外，同一请求里放了别的问题，同一个问题的答案也会略有变化（单独的 V1 和 V12 里的 V1 差约 0.01）。所以缓存键必须包含整组问题（计划里已经是这样）。

### 4.3 等级

参考等级取 Opus 两次的平均；「完全一致」指差 ≤ 0.5。

| 来源 | 全部 59 句：完全一致 / ±1 / 偏差 | 判为值得的 16 句（avg(V02) ≥ 0.48）：完全一致 / ±1 / 偏差 | 和参考的 Spearman |
|---|---|---|---|
| V0 朴素 score（规格现状） | 18 / 47 / +1.01 | 9 / 13 / +0.81 | 0.70 |
| **L2 分级描述 score** | **37 / 59 / +0.33** | **10 / 16 / +0.06** | **0.77** |
| L2 期望 | 同上 | 同上 | 0.77 |
| V3 score | 38 / 58 / +0.38 | | 0.77 |
| Sonnet | 33 / 58 / +0.48 | 10 / 16 / +0.31 | 0.71 |
| Haiku | 46 / 58 / −0.03 | | 0.65 |
| （Opus A 对 B） | 46 / 59 | | |

- 朴素 score 整体偏高约 1 级：普通句被标成考研级。
- L2 在会显示出来的句子上几乎没有偏差。它的弱点是区分度不够：明确难句的 L2 score 全落在 1.7~2.4，换算后都是 4 级，参考给 5 级的 S02、S21、S31 也被定成 4 级。朴素 score 在这 10 句上反而 9/10 完全一致，但它会把误报句也抬到 4~5 级。综合来看用 L2；想多出一些 5 级，可以在实测后考虑 `2 + round(score + 0.3)`，现在的样本不够定这个数。

## 5. 费用

- 本次实验共花 **$0.255**：Jev 约 $0.025（约 830 次请求，含重复跑），Opus 参考标注 $0.19，Sonnet $0.03，Haiku $0.004。没有超过 $2 的上限。
- 每 1000 个候选句的估算：

| 判官 | 每句输入 token | 每千句 |
|---|---|---|
| Jev V0 | 426 | $0.018 |
| **Jev V02（推荐）** | **573** | **$0.024** |
| Jev V12 / V3 | 1029 / 1130 | $0.043 / $0.048 |
| Haiku 5.5（每批 8 句） | | ≈ $0.075 |
| Sonnet 5.5（每批 8 句，low） | | ≈ $0.55 |
| Opus 5.5（参考那种写法，含理由，medium） | | ≈ $1.6 |

- 按这个算，《傲慢与偏见》正文全书 1845 个候选句的 Jev 判定约 $0.045，日记 199 个候选句约 $0.005。真正花钱的是通过之后主模型写讲解。
- `cost.py` 里的 `JEV_IN=450` 应改成约 **580**（V02 实测平均 573）。

## 6. 顺带发现（初筛和提取）

10 句明确难句里有 2 句**初筛没选中**：
- **S57** `Only after looking out the window … did we realise …`：`NEG_OPENERS` 只有 `only then`、`only when`，缺 `only after / only by / only if / only in / only with / only once` 这类。建议改成「句首 only + 任意状语，后面跟助动词 + 主语」的通用规则。
- **S21** `OT all that Mrs. Bennet, however, …`：《傲慢与偏见》每章首字母是图片（`<img alt="N" …>`，放在 `span.letra` 里），`extract` 丢了它，正文变成「OT all that」。spaCy 因此分析错，这句没成为候选；网页正文本身也缺字。建议 `extract` 遇到单字母 alt 的行内图片时把 alt 文本拼进去。这是现有 bug，和长难句无关，但会影响所有带花体首字母的书。
- 候选的精度：本实验 47 个候选里明确难句只有 8 句、模糊 5 句。日记 17 个候选全部不是明确难句（只有 S40 是模糊）。初筛「宽一点」的定位没问题，靠 Jev 筛掉。

## 7. 建议

1. **Jev 一次请求两个问题**：`worth` 用现在的 W0（朴素那句话，不加锚例，不加 criteria），`level` 用 L2（每级带结构描述的 criteria，原文见 `judges.py` 的 `L2`）。state 只放句子原文，不放指标。
2. **判定**：`avg = (worth_p + level_score / 4) / 2`，`avg ≥ 0.50` 才解析（宁缺毋滥）；想多抓一点就用 0.48（多抓 S29，多误报 S13）。不要再单用 `worth ≥ 0.5`。
3. **等级**：`2 + round(L2 score)`，截到 2~7。不要用朴素 criteria 的 score。
4. **不设灰区交给 Sonnet**：Sonnet 本身偏宽，灰区里会再放进 6 个列举句或对话句；灰区约占 25% 的句子，每千句还要多花约 $0.14。Haiku 不可用。比较划算的保险是：通过 Jev 的句子本来就要交给主模型写讲解，允许主模型在讲解时回答「其实不值得」（`SYSTEM_EXPLAIN` 里加一个 worth=false 的出口），这几乎不花额外的钱。这一点本实验没有测。
5. 阈值是在 10 个正例上定的，Task 9 实测时应该让用户亲自看一遍「通过」和「差一点通过」（avg 在 0.45~0.55 之间）的句子，再微调。
6. 初筛补 `only + 状语` 倒装；`extract` 修首字母图片的问题。

## 8. 文件

都在 `/home/ops/.claude/jobs/69eee5d4/tmp/judge-exp/`：
- `sentences_exp.py`（计划 Task 1 的初筛代码副本）、`cands.py`（全书句子 → `all_sents.json`）、`build_testset.py` → `testset.json`
- `rubric.py`、`ref.py` → `ref.json`（Opus 两次标注）
- `judges.py`（所有 Jev 变体的问题原文、Claude 判官）、`v02.py` → `jev_res.json`、`claude_res.json`
- `analyze.py`、`analyze2.py`、`analyze3.py` → `feat.json`，`table.md`
- `lib.py`（缓存和计费），`cache/`（全部原始响应），`cost.json`（花费记录）

仓库没有改动。所有脚本都通过 `docker compose run -v <本目录>:/exp` 在开发容器里运行。

## 附：句子表（按 avg(V02) 从高到低）

「来源」：傲 n = 《傲慢与偏见》第 n 章（正文），日 n = 日记目录第 n 项。「参考」：**难** = Opus 两次都判值得，否 = 两次都不值得，模糊 = 两次不一致。「Opus A / B」：Y/n 表示是否值得，后面的数字是等级。p 是 noul 概率，s 是 0~4 的 score。Sonnet、Haiku 列：Y/n + 等级。

| id | 来源 | 初筛 | 参考 | Opus A / B | 理由（Opus A） | V0 p / s | V02 p / s | **avg** | V1 p | V3 p / s | V4 hard | Sonnet | Haiku | 句子 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S02 | 傲1 | 是 | **难** | Y5 / Y5 | However引导让步倒装＋so...that结构 | 0.67 / 2.90 | 0.67 / 2.38 | 0.633 | 0.74 | 0.81 / 2.77 | 0.85 | Y5 | Y5 | However little known the feelings or views of such a man may be on his first entering a neighbourhood, this… |
| S21 | 傲3 | 否 | **难** | Y5 / Y5 | Not all that长主语夹插入语，宾语后置 | 0.66 / 2.89 | 0.65 / 2.34 | 0.617 | 0.73 | 0.81 / 2.61 | 0.80 | Y5 | Y4 | OT all that Mrs. Bennet, however, with the assistance of her five daughters, could ask on the subject, was … |
| S36 | 傲4 | 否 | **难** | Y4 / Y5 | 双though让步，比较否定与状语前置 | 0.65 / 3.16 | 0.66 / 2.26 | 0.613 | 0.49 | 0.48 / 1.93 | 0.39 | Y4 | n4 | Bingley was endeared to Darcy by the easiness, openness, and ductility of his temper, though no disposition… |
| S31 | 傲3 | 是 | **难** | Y5 / Y5 | 双重否定，定语从句内含形式主语 | 0.66 / 2.94 | 0.65 / 2.22 | 0.603 | 0.50 | 0.55 / 2.18 | 0.59 | Y4 | n3 | Your sisters are engaged, and there is not another woman in the room whom it would not be a punishment to m… |
| S30 | 傲3 | 是 | 否 | n3 / n3 | enough for sb to do，定语从句线性 | 0.60 / 2.82 | 0.60 / 2.17 | 0.571 | 0.45 | 0.56 / 2.22 | 0.52 | Y4 | n3 | Elizabeth Bennet had been obliged, by the scarcity of gentlemen, to sit down for two dances; and during par… |
| S10 | 傲2 | 是 | 模糊 | Y4 / n3 | though后省略主谓，till引导时间状语 | 0.59 / 2.70 | 0.59 / 2.17 | 0.566 | 0.52 | 0.56 / 2.10 | 0.58 | Y4 | n3 | He had always intended to visit him, though to the last always assuring his wife that he should not go; and… |
| S26 | 傲3 | 是 | **难** | Y4 / Y4 | report与of短语被定语从句隔开 | 0.58 / 2.75 | 0.57 / 2.09 | 0.546 | 0.47 | 0.49 / 1.88 | 0.50 | Y5 | n3 | His brother-in-law, Mr. Hurst, merely looked the gentleman; but his friend Mr. Darcy soon drew the attentio… |
| S23 | 傲3 | 是 | **难** | Y4 / Y4 | already had部分倒装＋when突发从句 | 0.59 / 2.40 | 0.59 / 1.98 | 0.542 | 0.64 | 0.60 / 2.31 | 0.71 | Y5 | Y4 | An invitation to dinner was soon afterwards despatched; and already had Mrs. Bennet planned the courses tha… |
| S40 | 日2 | 是 | 模糊 | n3 / Y4 | because从句内并列谓语 | 0.57 / 2.61 | 0.61 / 1.84 | 0.535 | 0.30 | 0.36 / 2.04 | 0.17 | n3 | n3 | Her words will bring understanding, and in time, reconciliation, because anyone who reads them will know an… |
| S16 | 傲2 | 是 | **难** | Y4 / Y4 | that of代词指代＋独立主格结构 | 0.56 / 2.45 | 0.56 / 1.97 | 0.526 | 0.44 | 0.55 / 2.21 | 0.58 | Y4 | n3 | The astonishment of the ladies was just what he wished—that of Mrs. Bennet perhaps surpassing the rest; tho… |
| S57 | 日58 | 否 | **难** | Y4 / Y4 | Only after倒装，状语较长 | 0.48 / 2.30 | 0.45 / 2.36 | 0.520 | 0.48 | 0.61 / 1.98 | 0.99 | Y4 | Y4 | Only after looking out the window and seeing both the sky and the buildings by the ring road on fire did we… |
| S27 | 傲3 | 是 | **难** | Y5 / Y4 | 多层并列，not all...could save否定主语 | 0.54 / 2.68 | 0.55 / 1.94 | 0.518 | 0.28 | 0.38 / 2.15 | 0.11 | Y5 | n4 | The gentlemen pronounced him to be a fine figure of a man, the ladies declared he was much handsomer than M… |
| S18 | 傲2 | 是 | 否 | n3 / n3 | or me either省略，句短 | 0.55 / 2.58 | 0.53 / 1.98 | 0.512 | 0.38 | 0.31 / 1.67 | 0.62 | Y4 | n3 | “I do not know how you will ever make him amends for his kindness; or me either, for that matter. |
| S06 | 傲1 | 是 | 模糊 | Y4 / n3 | 动名词复合结构，whichever...of语序分离 | 0.53 / 2.66 | 0.52 / 1.84 | 0.490 | 0.29 | 0.25 / 1.87 | 0.12 | Y4 | n3 | I dare say Mr. Bingley will be very glad to see you; and I will send a few lines by you to assure him of my… |
| S13 | 傲2 | 是 | 否 | n3 / n3 | No more have I省略倒装，句短 | 0.51 / 2.51 | 0.52 / 1.84 | 0.490 | 0.61 | 0.62 / 1.48 | 0.77 | Y4 | Y3 | “No more have I,” said Mr. Bennet; “and I am glad to find that you do not depend on her serving you.” |
| S15 | 傲2 | 是 | 模糊 | Y4 / n3 | 省略谓语，as与if从句层层前置 | 0.52 / 2.35 | 0.51 / 1.82 | 0.483 | 0.36 | 0.33 / 1.90 | 0.17 | Y4 | n4 | But if we do not venture, somebody else will; and after all, Mrs. Long and her nieces must stand their chan… |
| S29 | 傲3 | 是 | **难** | Y4 / Y4 | 表语前置全倒装＋非限制定语从句 | 0.54 / 2.44 | 0.53 / 1.71 | 0.479 | 0.36 | 0.52 / 1.92 | 0.47 | Y4 | Y4 | Amongst the most violent against him was Mrs. Bennet, whose dislike of his general behaviour was sharpened … |
| S32 | 傲3 | 是 | 否 | n3 / n3 | which指代前句，结构清楚 | 0.53 / 2.51 | 0.53 / 1.65 | 0.471 | 0.29 | 0.37 / 1.82 | 0.17 | n3 | n3 | Mary had heard herself mentioned to Miss Bingley as the most accomplished girl in the neighbourhood; and Ca… |
| S09 | 傲1 | 是 | 否 | n3 / n3 | so+形容词+a+名词...that，可顺读 | 0.52 / 2.79 | 0.52 / 1.68 | 0.470 | 0.24 | 0.32 / 1.76 | 0.20 | Y5 | n3 | Mr. Bennet was so odd a mixture of quick parts, sarcastic humour, reserve, and caprice, that the experience… |
| S01 | 傲1 | 是 | 模糊 | Y4 / n3 | it作形式主语，that主语从句后置 | 0.50 / 2.37 | 0.51 / 1.57 | 0.451 | 0.34 | 0.33 / 1.21 | 0.40 | Y4 | n3 | IT is a truth universally acknowledged, that a single man in possession of a good fortune must be in want o… |
| S33 | 傲3 | 是 | 否 | n2 / n3 | 口语并列句 | 0.49 / 1.96 | 0.50 / 1.46 | 0.432 | 0.22 | 0.21 / 1.26 | 0.04 | n3 | n3 | I was so vexed to see him stand up with her; but, however, he did not admire her at all; indeed, nobody can… |
| S24 | 傲3 | 是 | 否 | n3 / n3 | 宾语从句并列，可顺读 | 0.49 / 2.16 | 0.47 / 1.56 | 0.430 | 0.23 | 0.27 / 1.66 | 0.09 | n4 | n3 | She could not imagine what business he could have in town so soon after his arrival in Hertfordshire; and s… |
| S37 | 日2 | 是 | 否 | n3 / n3 | how从句带插入语，可顺读 | 0.48 / 2.31 | 0.48 / 1.47 | 0.424 | 0.16 | 0.24 / 1.87 | 0.06 | Y4 | Y4 | After we have read it, we may still not know what war is, but we understand so much more how it is for thos… |
| S22 | 傲3 | 否 | 否 | n3 / n3 | 分号并列，线性叙述 | 0.49 / 2.54 | 0.50 / 1.30 | 0.412 | 0.22 | 0.19 / 1.25 | 0.04 | n3 | n3 | They attacked him in various ways, with barefaced questions, ingenious suppositions, and distant surmises; … |
| S25 | 傲3 | 是 | 否 | n2 / n2 | 时间状语从句加同位列举 | 0.45 / 2.31 | 0.49 / 1.32 | 0.410 | 0.26 | 0.35 / 1.19 | 0.66 | n3 | n2 | And when the party entered the assembly-room, it consisted of only five altogether: Mr. Bingley, his two si… |
| S04 | 傲1 | 是 | 否 | n3 / n3 | 并列that宾语从句，线性罗列 | 0.41 / 2.28 | 0.43 / 1.55 | 0.409 | 0.21 | 0.21 / 1.78 | 0.06 | Y4 | n3 | “Why, my dear, you must know, Mrs. Long says that Netherfield is taken by a young man of large fortune from… |
| S52 | 日19 | 是 | 否 | n3 / n3 | As for话题加宾语从句 | 0.41 / 2.10 | 0.42 / 1.59 | 0.409 | 0.20 | 0.22 / 1.49 | 0.31 | Y4 | n3 | As for the kind of missile that caused all this, the emergency workers are saying that it was a submunition… |
| S47 | 日9 | 是 | 否 | n3 / n3 | 非限制定语从句插入主谓间，较短 | 0.41 / 2.04 | 0.42 / 1.58 | 0.407 | 0.26 | 0.44 / 2.04 | 0.20 | Y4 | Y4 | One of them, which I believed at the time, made me think that writing this diary might end up being a waste… |
| S54 | 日34 | 是 | 否 | n3 / n3 | 宾语从句内含让步与原因状语 | 0.36 / 1.82 | 0.36 / 1.60 | 0.380 | 0.17 | 0.17 / 1.62 | 0.11 | Y4 | n3 | They said that, even though we didn’t have a consent document from Mum, and even though Granny didn’t have … |
| S50 | 日13 | 是 | 否 | n3 / n3 | 宾语从句内含条件句，线性 | 0.42 / 1.62 | 0.42 / 1.20 | 0.360 | 0.14 | 0.24 / 1.68 | 0.05 | n3 | n3 | Inna refuses to join us because it’s quiet now and she’s worried that if the house was to collapse from an … |
| S08 | 傲1 | 是 | 否 | n3 / n2 | see+宾语+不定式，结构线性 | 0.48 / 2.06 | 0.48 / 0.93 | 0.356 | 0.21 | 0.21 / 1.28 | 0.06 | n3 | n3 | “But I hope you will get over it, and live to see many young men of four thousand a year come into the neig… |
| S11 | 傲2 | 是 | 否 | n2 / n2 | 简单宾语从句和原因状语 | 0.42 / 1.94 | 0.42 / 1.09 | 0.346 | 0.18 | 0.20 / 1.31 | 0.04 | n3 | n2 | “We are not in a way to know what Mr. Bingley likes,” said her mother, resentfully, “since we are not to vi… |
| S34 | 傲3 | 否 | 否 | n3 / n3 | 省略罗列，结构平铺 | 0.41 / 1.93 | 0.42 / 1.07 | 0.344 | 0.37 | 0.39 / 0.91 | 0.17 | Y4 | n3 | Then, the two third he danced with Miss King, and the two fourth with Maria Lucas, and the two fifth with J… |
| S42 | 日6 | 是 | 否 | n3 / n3 | 定语从句加同位语，线性 | 0.37 / 1.63 | 0.39 / 1.19 | 0.344 | 0.12 | 0.14 / 1.45 | 0.06 | n3 | n3 | There is a beautifully paved street that leads up to the Derzhprom, a group of tall buildings in Freedom Sq… |
| S20 | 傲2 | 是 | 否 | n3 / n3 | 并列动名词带疑问词从句 | 0.39 / 2.20 | 0.38 / 1.20 | 0.340 | 0.17 | 0.23 / 1.43 | 0.15 | n3 | n3 | The rest of the evening was spent in conjecturing how soon he would return Mr. Bennet’s visit, and determin… |
| S53 | 日19 | 是 | 否 | n3 / n3 | so...that内含虚拟条件 | 0.35 / 1.73 | 0.35 / 1.31 | 0.339 | 0.15 | 0.19 / 1.52 | 0.12 | n3 | n3 | The front door was so bashed up that even if Granny had managed to get the key over there, it wouldn’t have… |
| S48 | 日9 | 是 | 否 | n3 / n3 | 无谓语分词片段 | 0.40 / 1.31 | 0.39 / 1.14 | 0.338 | 0.43 | 0.55 / 1.31 | 0.48 | n3 | Y3 | Hiding in the basement under our apartment in the first few hours of the war, playing games with the other … |
| S17 | 傲2 | 是 | 否 | n2 / n2 | 简单并列，分词作状语 | 0.39 / 1.95 | 0.39 / 1.12 | 0.335 | 0.20 | 0.21 / 1.35 | 0.07 | n3 | n2 | “Now, Kitty, you may cough as much as you choose,” said Mr. Bennet; and, as he spoke, he left the room, fat… |
| S39 | 日2 | 是 | 否 | n3 / n3 | 省略关系词，独立主格罗列 | 0.32 / 1.78 | 0.33 / 1.26 | 0.323 | 0.20 | 0.34 / 1.53 | 0.25 | Y4 | Y4 | Then there was the wounded soldier I’d see on the way to school, sitting on the pavement outside the shop, … |
| S14 | 傲2 | 是 | 否 | n2 / n3 | 并列句，简单原因状语 | 0.37 / 1.76 | 0.36 / 1.02 | 0.307 | 0.18 | 0.14 / 0.93 | 0.03 | n3 | n3 | “Ay, so it is,” cried her mother, “and Mrs. Long does not come back till the day before; so, it will be imp… |
| S49 | 日9 | 是 | 否 | n3 / n3 | 同位语从句加原因状语 | 0.33 / 1.52 | 0.35 / 1.05 | 0.306 | 0.11 | 0.13 / 1.24 | 0.05 | n3 | n3 | There’s talk that the water and electricity in the city will have to be cut off tomorrow as they can’t keep… |
| S19 | 傲2 | 是 | 否 | n2 / n2 | 让步状语加宾语从句 | 0.34 / 1.69 | 0.34 / 1.02 | 0.297 | 0.17 | 0.29 / 1.56 | 0.06 | n3 | n3 | Lydia, my love, though you are the youngest, I dare say Mr. Bingley will dance with you at the next ball.” |
| S07 | 傲1 | 是 | 模糊 | Y4 / n3 | none of them同位插入，something more of特殊搭配 | 0.35 / 1.94 | 0.38 / 0.85 | 0.296 | 0.16 | 0.18 / 0.93 | 0.04 | n3 | n2 | “They have none of them much to recommend them,” replied he: “they are all silly and ignorant like other gi… |
| S05 | 傲1 | 是 | 否 | n2 / n2 | it形式主语，简单并列 | 0.33 / 1.14 | 0.33 / 1.03 | 0.294 | 0.14 | 0.11 / 0.91 | 0.01 | n3 | n3 | But it is very likely that he may fall in love with one of them, and therefore you must visit him as soon a… |
| S35 | 傲4 | 否 | 否 | n3 / n3 | 并列谓语省略主语，线性 | 0.34 / 1.68 | 0.34 / 0.84 | 0.275 | 0.17 | 0.13 / 0.58 | 0.03 | n3 | n3 | He did look at it, and into it, for half an hour; was pleased with the situation and the principal rooms, s… |
| S45 | 日9 | 是 | 否 | n3 / n3 | which指代前句，结构清楚 | 0.27 / 1.54 | 0.27 / 1.12 | 0.275 | 0.12 | 0.20 / 1.53 | 0.08 | n3 | n3 | At first, I thought it was a car being crushed into scrap metal, which would have been weird because I don’… |
| S59 | 日58 | 是 | 否 | n3 / n3 | 分词状语与宾语从句，线性 | 0.28 / 1.28 | 0.29 / 1.04 | 0.275 | 0.10 | 0.13 / 1.40 | 0.01 | n3 | n3 | In the morning, I woke up thinking that it was all just a bad dream, but I snapped out of it as soon as I h… |
| S44 | 日6 | 否 | 否 | n2 / n2 | 并列句加定语从句 | 0.34 / 1.48 | 0.33 / 0.81 | 0.266 | 0.09 | 0.12 / 0.63 | 0.02 | n3 | n3 | The windows in the living room look out towards the city and the windows in the bedroom face some houses an… |
| S28 | 傲3 | 是 | 否 | n3 / n3 | 谓语并列，线性罗列 | 0.34 / 1.91 | 0.35 / 0.72 | 0.265 | 0.13 | 0.11 / 0.50 | 0.01 | n3 | n2 | Mr. Darcy danced only once with Mrs. Hurst and once with Miss Bingley, declined being introduced to any oth… |
| S12 | 傲2 | 是 | 否 | n2 / n3 | 两个并列that宾语从句 | 0.26 / 1.51 | 0.27 / 0.95 | 0.254 | 0.11 | 0.09 / 0.88 | 0.02 | n3 | n2 | “But you forget, mamma,” said Elizabeth, “that we shall meet him at the assemblies, and that Mrs. Long has … |
| S41 | 日6 | 是 | 否 | n2 / n3 | 简单转折和时间从句 | 0.30 / 0.61 | 0.31 / 0.74 | 0.247 | 0.07 | 0.13 / 1.05 | 0.00 | n3 | n3 | I live with my Granny Iryna, but when Mum comes to visit from Turkey, I stay with her at my other grandpare… |
| S56 | 日58 | 是 | 否 | n3 / n3 | 动名词作主语 | 0.23 / 1.45 | 0.22 / 1.03 | 0.239 | 0.12 | 0.33 / 1.66 | 0.07 | n3 | n3 | Leaving the basement to get some fresh air was terrifying, especially if the shelling started while you wer… |
| S38 | 日2 | 是 | 否 | n3 / n3 | 冒号后长列举，结构平 | 0.24 / 1.96 | 0.26 / 0.76 | 0.225 | 0.07 | 0.11 / 1.11 | 0.01 | n3 | n3 | I have written often about war in my stories: ancient wars; world wars; of man’s inhumanity to man; of our … |
| S55 | 日58 | 否 | 否 | n2 / n2 | some...others并列 | 0.24 / 1.86 | 0.24 / 0.83 | 0.224 | 0.08 | 0.07 / 0.45 | 0.02 | n3 | n3 | Some of us fled the city on the very first day, some held on until the very last second, and others are sti… |
| S51 | 日19 | 否 | 否 | n2 / n2 | 宾语从句列举 | 0.24 / 1.08 | 0.24 / 0.71 | 0.209 | 0.07 | 0.06 / 0.25 | 0.01 | n3 | n2 | They’re saying that bombs also hit the zoo, Derzhprom, Gorky Park, the university and the opera house, as w… |
| S03 | 傲1 | 否 | 否 | n2 / n2 | 简单对话，宾语从句 | 0.26 / 1.67 | 0.26 / 0.56 | 0.200 | 0.10 | 0.09 / 0.32 | 0.06 | n3 | n2 | “My dear Mr. Bennet,” said his lady to him one day, “have you heard that Netherfield Park is let at last?” |
| S58 | 日58 | 否 | 否 | n2 / n2 | 简单句加介词短语 | 0.25 / 0.77 | 0.26 / 0.36 | 0.175 | 0.06 | 0.05 / 0.33 | 0.01 | n3 | n2 | I spent eleven days in the school basement before driving out of the city with my parents, granny and my ca… |
| S46 | 日9 | 否 | 否 | n2 / n2 | 宾语罗列 | 0.16 / 0.40 | 0.17 / 0.22 | 0.113 | 0.05 | 0.05 / 0.11 | 0.00 | n3 | n2 | I also took my laptop, paper and pencils in case I want to draw, a bit of food and some pillows and blankets. |
| S43 | 日6 | 是 | 否 | n2 / n2 | 简单状语从句 | 0.09 / 0.15 | 0.09 / 0.12 | 0.060 | 0.03 | 0.03 / 0.25 | 0.00 | n2 | n2 | Whenever I feel inspired, I sit down and paint. |
