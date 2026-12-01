# PaperTrace：把科研 PDF 解析成可以逐项核对的结构

PaperTrace 是一个可被 Agent 调用的 Skill。它把一篇科研论文的 PDF 解析成结构化结果：按正确
阅读顺序排列的正文、章节层级、表格的行列与合并单元格、公式、图表题注、脚注、参考文献、页眉
页脚。结果中的每一段文字、每一张表都带页码和坐标框，读不出的部分如实标注。

Agent 的入口是 `SKILL.md`。本文件面向使用和维护这个 Skill 的人。

## 它解决的四个问题

| 题目关注点 | 常见做法的问题 | PaperTrace 的做法 |
| --- | --- | --- |
| 提得全 | 页眉页脚混进正文，图内小字夹在段落里，丢了哪些字没有记录 | 页眉、页脚、页码单独列出；图内文字归入图；统计"提取到的词"与"已安放的词"，每次运行都给出这个数 |
| 排得对 | 按坐标排序会把左右两栏的同一行拼成一句；按文件存储顺序读，遇到存储顺序与阅读顺序不一致的文件就错 | 递归 XY 切分，加四条针对已知失败情形的规则，只依据版面位置 |
| 拆得清 | 表格只剩一行行文字，没有单元格和合并关系；分式的分子分母、求和号的上下限各占一行，跑到所属公式的前面或后面 | 由横线竖线和对齐空白重建行列；缺失的线段判定为合并单元格；表头下的短横线判定为两级表头。公式按位置把分式、上下限、根号、矩阵行接回一行，上下标另存一份带标记的文本 |
| 核得回 | 结果无法对回原文 | 每个区块、单元格、公式、参考文献条目都有页码和坐标框，每个判定都写明依据 |

## 快速开始

评测环境中案例在 `/input`，Skill 安装在 `/skills/weekly-skill`，不需要任何参数：

```bash
python3 /skills/weekly-skill/scripts/pt.py run        # 解析，写出 /app/output/result.json
python3 /skills/weekly-skill/scripts/pt.py finalize   # 核对结果是否满足输出契约
```

`task.md` 里有问题时，`run` 的报告会把每个问题和它点名的表格行、公式、题注、参考文献、小节并排
打印出来，并在 `/app/work/answers.json` 里备好待填的答案文件；报告最后的 `NEXT` 逐条写出接下来
要执行的完整命令。Agent 只需填写答案（原文用 `[[编号]]` 引用，不手抄），再执行两条命令：

```bash
python3 /skills/weekly-skill/scripts/pt.py set answers --file /app/work/answers.json
python3 /skills/weekly-skill/scripts/pt.py finalize
```

在自己的机器上用任意 PDF 试用：

```bash
python3 scripts/pt.py run --pdf paper.pdf --output out --work work
python3 scripts/pt.py outline --output out --work work
python3 scripts/pt.py table "Table 2" --format cells --output out --work work
```

完整的最小示例（生成样例 PDF、解析、补充答案、定稿）见 `examples/minimal/README.md`：

```bash
python3 scripts/pt.py example /tmp/pt-example    # 写出示例案例，并打印后续四条命令
```

不带 `--output`、`--work` 时，Linux 和 macOS 上使用 `/app/output`、`/app/work`，其他系统使用
当前目录下的 `output`、`work`。也可以用环境变量 `PAPERTRACE_INPUT`、`PAPERTRACE_OUTPUT`、
`PAPERTRACE_WORK` 指定。

## 命令

| 命令 | 作用 |
| --- | --- |
| `run` | 读取 `case.json`、`task.md` 和 PDF，解析并写出 `result.json` 等文件，打印一份简短报告 |
| `find 词语` | 在区块、表格单元格、图内文字、页眉页脚和页边文字中查找，返回编号、页码、坐标框和上下文。不区分大小写，复数算作该词，形近的符号互相匹配（− 与 -、ϵ 与 ε、∼ 与 ~、‖ 与 ∥）；词语独立出现的排在前面，出现在更长的词里的排在后面，默认显示 20 条；没有命中时说明查过哪些范围。`--regex`、`--role`、`--page`、`--any`、`--limit` |
| `show 编号...` | 打印区块、表格、图、公式、算法、脚注、参考文献或章节的完整内容。也接受原文印出的标签（`"Table 3"`、`"Figure 2"`、`"Algorithm 1"`、`"eq 8"`、`"section 3.1"`、`"ref 16"`、`"footnote 4"`），或一个类别名（`equations`、`tables`、`figures`、`algorithms`、`footnotes`、`references`、`sections`、`furniture`、`notes`），后者每项一行；某一类一项也没有时，说明程序把什么认作这一类。公式的编号 `e8` 是它在全文展示公式中的位置，不是印出的公式号 |
| `page N` | 列出某一页的所有区块，以及被排除的页眉页脚和页边文字；`--full` 打印每个区块的全文 |
| `outline` | 打印章节树 |
| `table 编号或标签` | 输出一张表，首行给出表的编号、页码、行列数、置信度及其依据，随后列出行分组（只起分组名作用的行及其统领的行）和加粗的单元格：`--format md`、`html`、`csv`、`cells`、`json` |
| `questions [题号...]` | 再次打印 `task.md` 中的问题，每个问题下面是它点名的内容在解析结果中的样子（表格的表头和相关行、公式原文、题注、参考文献条目、小节列表，或问题中的词在论文里出现的位置）；问的是文件本身（共几页、文字层还是 OCR、是否加密）时，列出的是本次运行测得的事实，并把这一行作为依据写进答案文件；给出题号时只打印这几题的完整内容。同时确认待填的答案文件存在 |
| `get [字段]` | 不带参数时列出 `result.json` 每个字段的类型、大小和开头；带字段名时打印该字段，如 `get authors`、`get answers[0].evidence`。值内部的定位默认缩写成"编号（页码）：文字"，`--full` 打印每个定位的坐标框 |
| `set 字段` | 写入 `result.json` 的一个字段并记入变更记录。**引用原文不要手抄**：值的文字里写 `[[eq 8]]`、`[[t4 r3 c2]]`、`[[a1 step 4]]`、`[[p7-b2]]`、`[[Figure 2]]`（题注）、`[[ref 16]]`，写入时会被换成该项在解析结果中的文本，逐字符一致。`[[t4]]`、`[[f2]]`、`[[a1]]` 是表、图、算法的题注，`[[t4 r3]]` 是表的一整行；写成 `[[a1 caption]]`、`[[caption of Table 3]]` 也认。`[[title]]`、`[[authors]]`、`[[abstract]]` 分别是完整的标题、作者姓名和摘要（标题分两行印成两个区块时也是完整的一条）。长段落只取其中几个词时写 `[[p7-b13: on two GPUs]]`，程序确认该区块含有这些词后只放入这些词；括号里的长段落编号（`（[[p7-b13]]）`，区块超过 240 个字符）视为出处而非引文，文字里保留编号、不放入整段。值里 `"evidence"` 键下的编号（区块 `p6-b15`、表 `t4`、单元格 `t4 r3 c2`、图 `f2`、公式 `e1`、算法 `a1` 或其中一步 `a1 step 15`、章节 `s4`，`title`、`authors`、`abstract`，或原文标签如 `"Table 4"`、`"eq 8"`）会被换成带页码与坐标框的定位；区块编号后加冒号和原文词句（`"p7-b13: on two GPUs"`）时，定位收窄到含这些词的那几行；`--evidence` 后的编号为整个字段添加定位。取值方式：`--file`、`--json`、`--text`、`--table t2:rows`、`--blocks p3-b4,p3-b5`、`--from-doc`、`--not-reported 原因`、`--cannot-determine 原因`。`--file` 给出的文件本意是 JSON 而解析不了时不会被当成一段文字写入：代码围栏、结尾多余的逗号、文字里没有转义的引号和换行会被修正并说明，其他错误连同出错的那一行一起报出。写入的是 `task.md` 问题的答案时，逐条检查并以 `TO MEND:` 列出必须改的：答案为空、没有依据、`[[编号]]` 对不上任何内容；答案里的数字在论文中不存在时以 `NOTE:` 提示（笔误就改，自己数出或算出的数字保留，`finalize` 照常通过并记入不确定性）。每条命令最后一行 `NEXT:` 写明下一步 |
| `note 文字` | 把自己看到的缺陷或答案的局限记入 `uncertainty`，默认级别为 warning；`--id`（可用逗号给出多个编号）、`--page`、`--severity` |
| `finalize` | 检查 `case_id`、状态、契约的每个字段和每个问题的答案是否齐全，输出 `FINAL OK` 或 `NOT FINAL` 及问题清单；通过时另打印解析统计和需要在答复中说明的局限条数。答案为空时不通过；没有依据、数字在论文中不存在这类较弱的问题只拦一次，保持原样再次执行即通过，并记入 `uncertainty`，不会让一次运行卡在循环里 |
| `doctor` | 列出本机可用的 PDF 工具、OCR 语言 |
| `selftest` | 生成一份已知答案的双栏样例，解析后核对 17 项事实 |
| `benchmark` | 在已知答案的合成版式上，对比 PaperTrace 与各 PDF 工具的纯文本提取；`--pdf 文件...` 改为统计你自己的 PDF；`--backend` 指定 PaperTrace 用哪种工具读取 |
| `example 目录` | 写出最小示例案例 |

`run` 的选项：`--input`、`--output`、`--work`、`--pdf`、`--password`、`--backend`（`pymupdf`、
`pdfminer`、`poppler`、`pypdf`）、`--time-budget 秒数`（默认 480）、`--no-ocr`、`--no-overlays`、
`--no-reexec`。

## 输出

| 文件 | 内容 |
| --- | --- |
| `result.json` | 案例结果：`case_id`、输出契约的每个字段、`status`、`status_reason`、`summary`、`sources`、`evidence`、`uncertainty`、`change_log`、`quality`、`handover`、`artifacts`、`contract_report`，`finalize` 之后还有 `finalized`。契约只列结构（章节、表格、公式等）而没有存放正文的字段时，另写一个 `full_text`：按阅读顺序的全文，不含页眉页脚 |
| `document.json` | 完整解析：`metadata`（标题、作者及每位作者的单位与邮箱、摘要、关键词），按阅读顺序的 `blocks`，以及 `sections`、`tables`、`figures`、`equations`、`algorithms`（算法框的题注、逐行步骤、每步的坐标框与缩进）、`footnotes`、`references`、`furniture`、`margin_text`（页边竖排文字，如预印本戳记）、`pages` |
| `document.md` | 按阅读顺序的全文 Markdown，每个区块后附编号、页码和坐标框 |
| `evidence_index.md` | 每个区块一行：编号、页码、坐标框、角色、判定依据 |
| `tables/tN.md`、`.html`、`.csv` | 每张表；HTML 保留合并单元格 |
| `pages/page-NNN.png` | 页面图（110 dpi），标出每个区块的外框、编号和角色（`page-008.png` 上的 `b12 table` 即区块 `p8-b12`），一眼可见栏序是否读对 |
| `run_log.txt` | 本机工具清单和运行步骤 |

字段的完整说明见 `references/output-schema.md`。坐标约定：`page` 为从 1 起的 PDF 页码；
`bbox` 为 `[x0, y0, x1, y1]`，单位是 PDF 点，原点在页面左上角。

## 输出契约的适配

`case.json` 的格式由出题方决定，程序不假设任何固定格式。契约可以是字段名列表、字段对象列表、
"字段名 → 说明"的映射、类 JSON Schema 的对象、必填与选填两个列表、按文件名分组的映射，或嵌套
模板。契约里的每个字段都会出现在 `result.json` 中：

- 程序认识的字段名（如 `sections`、`章节`、`图`、`table_structures`）直接用解析结果填好。
- 契约给出了各组成部分的对象（如 `"structure": {"sections": ..., "tables": ...}`）按各部分的
  名称分别填写；`table_count`、`表格数量` 这类"数量"字段填解析得到的个数；要求对某部分作出评价
  或判断的字段（`table_quality_assessment`、`表格评价`）留给 Agent。
- `text`、`full_text`、`content`、`全文` 得到完整文本：正文、图表题注、表格各行（单元格以制表符分隔）、
  公式、脚注、参考文献，按阅读顺序排列，不含页眉页脚；夹在一段话两部分之间的题注、表格或脚注
  排在整段之后，不会把一句话切开。`body`、`body_text`、`正文` 只得到正文。契约只列结构而没有
  存放正文的字段时，全文仍以 `full_text` 写入结果，报告中会说明。
- `authors` 默认是姓名列表；契约的说明里提到单位、邮箱或 `name` 键时（如"array of {name,
  affiliation, email}"），每位作者给出一个对象：姓名、单位、邮箱，以及把姓名和单位对应起来的
  依据（姓名正下方的地址、相同的上标记号，或全文只有一个单位）；契约点名的键（`affiliation`、
  `email`、`单位`、`邮箱`）各带一个值，列表形式的 `affiliations`、`emails` 同时保留。
  `author_details`、`emails` 可单独索取。单位里不含邮箱地址。
- 契约自带状态词时，按契约的写法填写：`completed | partially_completed | failed` 下，有字段未填
  时写 `partially_completed`。每条命令都会打印它写入的字段名和状态词。
- 只是名称相近的字段照填，并列出请 Agent 确认。
- `summary`、`method`、`result` 这类有日常含义的名称照填，同时列出契约原文，因为题目的意思
  可能不同。
- 程序不认识的字段（如 `answers`）留空并列在 `NEEDS YOU` 下，由 Agent 依据 `task.md` 用 `set`
  填写。有字段为空时状态是 `partial`，`finalize` 不通过。
- `task.md` 里的问题（引出问题的那一行用反引号点名了契约字段，或列表里半数以上的条目带问号）
  会被逐条识别。程序不回答问题，只把问题点名的内容查出来：`Table 3`、`表 3`、`Figure 2`、
  `公式 (14)`、`Algorithm 2`、`第 4 节`、`参考文献 [16]`、`脚注 3`、附录、致谢；没有点名任何编号
  的问题，列出问题中的词（中文问题另查一小张常用词对照表，如"数据集"查 `dataset`）在论文里出现
  的次数和最相关的三处，论文里没有的词明确写出 `NOT in the paper`。答案文件里每一项的键名取自
  `task.md` 的写法（如"每项包含 `question`、`answer`、`evidence`"），`evidence` 预先填好问题点名的
  编号。

## 方法概要

1. **提取。** 四种后端（PyMuPDF、pdfminer、poppler 命令行、pypdf）输出同一种中间形式：带页码、
   坐标框和字体信息的词。版面分析只写一遍，换工具不换结果形态。没有文字层的页面交给 tesseract。
2. **页眉页脚。** 页面上下边缘的行，满足"只有页码""掩去数字后在多页重复""位于最外缘、与正文
   隔开，并且其他页在同一位置也有这样的行"之一，才判为页眉页脚，并记录是哪一条。页首第一行里
   分式的分子、图顶端的刻度数字不是页码：页码独占一行，并且每页印在同一高度。没有页眉、正文
   紧贴页面上缘的论文，每栏第一行不会被当成页眉。首页正文区域之下的会议说明（"34th Conference
   on Neural Information Processing Systems ..."）判为页脚，首页的脚注不受影响。页边竖排的文字
   （如 arXiv 戳记）单独列出。
3. **阅读顺序。** 递归 XY 切分，并针对已知失败情形各加一条规则：两栏段落间隙恰好对齐、公式与
   编号被当成两栏、个别长行跨过栏间空白、页面中间的通栏块、两栏顶端并排的两个标题。
4. **公式。** 先把字形放回原位：TeX 扩展字体里没有 Unicode 的求和号、根号、大括号按字形编码
   认出，重音符号并回它的字母，用短横线画出来的下划线还原成字符（`conv3_1`、网址里的
   `very_deep`），根号落到被开方数所在的行，上下标（含上下标的上下标）在 `text`
   中标出（`128^{2}`、`x_{i}`），不带标记的原字符另存于 `plain`；黑板体、花体、哥特体字母写成
   对应的 Unicode 字母（`𝔼`、`ℝ`、`ℒ`）。再把一个公式占据的几行接成一行：分式写成 `a/b`，
   分母不止一个因子时加括号（`1/(2σ_{t}^{2})`），分式后面紧跟因子或前面是函数名时整个分式加括号
   （`(1/N) ∑ x`、`log (p/q)`）；上下限写成运算符的上下标；根号后接被开方数，被开方数不止一个
   字母或数字时加括号（`√(Tv̂_{T,i})`）；高括号之间的各行写成 `(a b; c d)`，分段定义写成
   `{a if x; b if y}`。只补上一行文字读起来与页面一致所必需的括号，不生成 LaTeX；印出来的各行
   原样保留在 `blocks[].lines[].rows`，`show eN` 会把它们列在一行写法的下面。句子中间夹着两行高
   的分式时，这一行与上下行的间距变大，段落仍保持为一个区块。
5. **角色。** 标题、作者、单位、摘要、关键词、各级标题、题注、公式、算法、脚注、参考文献、列表、
   代码，每个判定写明依据和所用数值。作者与单位按页面给出的关系对应；邮箱地址不并入单位。
   用缩小的大写字母排成的小型大写字母，在 `text` 中读作小写（"Adam: A Method"），文件里存的
   大写字母保留在 `plain`。标题里夹着公式（公式字体不是粗体）仍判为标题；与一级标题同字号的
   无编号粗体标题（如"Broader Impact"）是一级章节；段首的粗体小标题（以句点、冒号结束，或其后
   空出一个字宽）记在区块的 `run_in_heading` 中。脚注须以记号开头且记号之后是文字，图旁坐标轴
   的一串数字不是脚注。参考文献的标签可以是编号，也可以是 `[BCV13]` 这样的字母数字键。
6. **表格。** 横线界定范围，竖线或共有空白定列；缺失的线段即合并单元格；只覆盖部分列的短横线
   把表头分成两级；题注在表上还是表下，按全文惯例判断；跨页续表相互关联。题注写作"Figure N"的
   数值表仍然是表（`captioned_as: "figure"`），同时列在图里并指向这张表。并排的两张表即使横线
   首尾相接也分别成表。只在首格写着分组名的行（夹在两条横线之间，或为粗体）记为行分组
   （`row_groups`，含它统领的行）；正文区里加粗的单元格标记 `bold`（通常是该列的最好结果）。
7. **图。** 位图和成簇的矢量笔画是图的区域，图内文字（含上下标标记）归入图。页面只显示了一部分
   的图片（`\includegraphics` 的 `trim`、`clip`），文件给出的是整张图的外框，会盖住题注和正文；
   用 PyMuPDF 时按文件里的裁剪路径取实际显示的部分，其他后端以横穿外框边缘的正文行为界。
8. **质量事实。** 词覆盖率、按坐标排序会混栏的行数、各类编号是否连续，都从当前文件数出来。
9. **把题目和解析结果对上。** 识别 `task.md` 中的问题，按印出的标签（而不是程序内部编号）找到每个
   问题点名的表、图、公式、算法、小节、参考文献和脚注；表格只给表头和含有问题中词语的行，分组行
   连同它统领的行一起给出。这样弱一些的模型不必自己在"表 6 是 t7"这类对应关系上绕路，
   也不必为每个问题各发一次查询。

细节见 `references/method.md`。

## 实测结果

以下数字由 `pt.py benchmark` 在 2026-11-30 测得，任何人都可以重跑。完整表格和读法见
`references/benchmark.md`。

**合成版式上的阅读顺序**（每个版式的正确顺序已知，共 7 个）：

| 读法 | 读对的版式数 |
| --- | --- |
| PaperTrace | 7 |
| PyMuPDF `get_text()` | 5 |
| pypdf `extract_text()` | 5 |
| pdfminer `extract_text()` | 2 |
| 按坐标排序、pdfplumber `extract_text()`、`pdftotext`、`pdftotext -layout` | 各 1 |

双栏样例中，上述纯文本读法都把 2 行页眉留在正文里，PaperTrace 为 0。结构检查 21 项全部通过：
表格行列、合并单元格、两级表头、无线表、标题层级、跨页段落，以及分式、带上下限的求和、根号、
行内小分式、通栏宽的公式、编号另起一行的公式、算法块、小型大写标题、编号列表与编号脚注、
正文紧贴页面上缘时的每栏首行、题注写作图的数值表、没有编号的参考文献列表。
用 pdfminer 读取同样是 21 项；只有 poppler 时 18 项（看不到短分数线）；只有 pypdf 时 4 项。

**十篇公开论文**（arXiv 1512.03385v1、1706.03762v5、1810.04805v2、1506.01497v3、1412.6980v9、
1502.03167v3、1406.2661v1、1312.6114v11、2006.11239v2、2002.02126v4，9 至 25 页）：解析耗时在同一天
的三次测量中为 0.7 至 5.2 秒；五篇双栏论文中 42 % 至 58 % 的文本行同时含有两栏的词，按坐标排序会把它们各自拼成一行；
提取到的词全部安放；章节、公式、图、表、参考文献的编号均无缺号。公式方面，Adam 论文找到 32 个
公式（12 个带编号，编号 1 至 12 无缺号），其中 27 个含分式、根号或上下限并被接成一行；DDPM 26 个
中 25 个，LightGCN 17 个（全部带编号）中 12 个。DDPM 一文数出 4 张表、19 幅图、0 条脚注，与论文
印出的 Table 1 至 4、Figure 1 至 19 一致。这些数字由程序从文件中数出，没有与人工标注对比；
编号自检全部通过并不说明数量正确，DDPM 的表和图在逐页对照之前就曾数成 5 张和 21 幅。

同样十篇改用 pdfminer 读取：六篇的章节、表格、图、公式、脚注、参考文献数量与 PyMuPDF 相同，另外
四篇各有出入（一篇把三幅矢量图里的标注读成了标题，一篇把一条长分数线读成了表格线，一篇漏了
一个小节标题，一篇少一个章节）。只有 poppler 时标题明显变少（BERT 一文 17 个，PyMuPDF 为 32 个），
公式保持逐行顺序。所以后端按 PyMuPDF、pdfminer、poppler、pypdf 的顺序选用；只剩后两种时，`run` 的报告
会写明缺什么，并给出安装 PyMuPDF 的命令，由 Agent 决定是否尝试。各项数字见
`references/benchmark.md` 第 3 节。

**弱模型实测**（2026-12-01）：用 DeepSeek Harness 0.2.2-rc.5 的 `headless` 模式接入 27B 参数的
`qwen3.8-27b`，在比赛的预算内（64 次模型请求、900 秒、每次回复 16384 token）跑 8 个自拟案例：三篇各
七问的论文（双栏、嵌套契约、中文字段名并改用 pdfminer 读取）、一个无问题但要另交两个文件的案例、
一个按文字说明填字段的案例、口令写在附带说明里的加密 PDF、没有任何口令的加密 PDF、三页扫描件。
提示词不提 Skill 的名字。加载本 Skill 时，两种提示词下 16 次运行全部交付并通过事先写好的检查
（每个案例 4 至 9 项：结果已定稿、契约字段齐全、程序填好的字段未被改动、每个答案与原文一致并带
依据），每次 5 至 14 次请求，中位数 8 次，46 至 334 秒。不加载 Skill 时，同一模型在其中 4 个案例上
一个也没有交付：三次因单次回复超过 16384 token 中止，一次在 900 秒处被截断，输出目录里没有
`result.json`。这些案例和问题由作者编写，不是正式赛题；每种配置只跑了一次，Agent 的 shell 是
Windows 上的 PowerShell。各案例的数字见 `references/benchmark.md` 第 4 节。

## 依赖与安装

Skill 本身不需要安装，只用 Python 标准库，并在运行时探测机器上已有的工具：

| 用途 | 需要 | 说明 |
| --- | --- | --- |
| 运行 | Python 3.7 或更高 | 语法按 3.7 检查；开发和测试在 3.11.2 上进行 |
| 文字提取（任一即可） | PyMuPDF、pdfminer.six（装了 pdfplumber 即有）、poppler 命令行（`pdftotext`）、pypdf 或 PyPDF2 | 按此顺序选用，前一个失败时换下一个。只有 pypdf 时没有坐标，也不重建表格，结果中会说明 |
| 扫描页 OCR | `tesseract`，加任一页面渲染器（PyMuPDF、`pdftoppm`、pypdfium2、`mutool`） | 缺少时，无文字层的页面报告为未读 |
| 页面图 | PyMuPDF，或 Pillow 加任一渲染器 | 缺少时跳过，不影响结果 |

测试过的版本：PyMuPDF 1.27.2.3、pdfminer.six 20251230、pdfplumber 0.11.9、pypdf 3.17.4、
PyPDF2 3.0.1、pypdfium2 4.30.0、Pillow 10.4.0、poppler 26.11.0、tesseract 5.4.0（语言包
`eng`、`chi_sim`、`osd`）。

如需在自己的机器上补装：`pip install pymupdf`（推荐），或 `pip install pdfminer.six`、
`pip install pypdf`，或安装 poppler-utils。`pt.py doctor` 会列出当前可用的工具。

没有配置文件。环境变量：`PAPERTRACE_INPUT`、`PAPERTRACE_OUTPUT`、`PAPERTRACE_WORK` 指定目录；
`PAPERTRACE_DISABLE=fitz,pdftotext` 临时屏蔽某些模块或工具，用于测试回退路径。

所有脚本均为本作品编写，没有打包第三方代码，也没有预制答案。样例 PDF 由
`scripts/papertrace/minipdf.py` 用标准库生成。

## 适用范围

- 有文字层的科研论文 PDF：单栏、双栏、三栏，中英文。
- 扫描版或文字层损坏的 PDF：机器上有 tesseract 时用 OCR 读取。
- 任务形式：解析成结构、按结构提取内容、基于原文回答问题并给出定位。

## 限制

- 公式写成一行文本并标出上下标，不生成 LaTeX，也不检查公式的含义。嵌套很深的结构（上下限
  再分几行、分式里的行内求和、小分式的分子里再有分式）可能仍按印刷的行序给出；印出来的各行
  保留在结果中，可以对照。
- 分数线和根号上的横线要以矢量线的形式读到。只有 poppler 可用时，线条来自低分辨率渲染，短的
  分数线看不到，这类公式保持行序并标为 `equations_flattened`。
- TeX 字体和 Symbol 字体之外、没有 Unicode 映射的字形会被略去并计数（`unmapped_glyphs`）；夹在
  一个词的字母之间的这类字形保留为符号 `�`，同一条说明会给出这类词的个数，不猜测它原本是什么。
- 行末断词按文档自身的写法合并：文档在行内写过带连字符或不带连字符的形式时以它为准；两种都
  没写过时，前后两半都是文档在行内单独用过的词（各不少于四个字母）才保留连字符，例如
  `single-` + `model`。文档别处从未连写过的合成词可能因此多出一个连字符，原始行保留在
  `blocks[].lines` 中可供核对。
- 无线表靠对齐重建；这类表中跨行折返的单元格可能被拆成两行，表的 `issues` 会注明。
- 作者姓名按分隔符切分，带前缀或特殊顺序的姓名需要核对。作者与单位只按三种依据对应（姓名
  正下方的地址、相同的上标记号、全文只有一个单位）；都不成立时该作者的单位留空。
- 用 pdfminer 或 poppler 读取真实论文时，结果比 PyMuPDF 差，差在哪里见上文"实测结果"。
- 夹有不同字号的几行短示例（正文字号的行之间一行打字机字体）可能被拆成每行一个区块；文字和
  顺序不变。
- 算法框的步骤按行给出，并记录每步的缩进量；不重建循环的嵌套结构。
- 公式下方花括号（underbrace）所带的标注另起一行，与它所标的项脱开；花括号本身没有 Unicode
  映射，计入 `unmapped_glyphs`。
- 二元运算符两侧的空格照页面原样：排得很紧的行里空格被压缩，同一篇论文中会同时出现
  `+(1−β_{2})` 和 `(1 − β_{2})`。
- 粗体只在表格单元格和段首小标题上保留；公式里的粗体向量读作普通字母。
- 两组并排的浮动体（每栏各有图、题注和算法框）在区块顺序中先列两幅图，再列左栏、右栏；
  题注与图的对应关系和全文顺序不受影响。
- 三栏及以上、栏数混排的页面只在合成版式上测试过。
- 只有 pypdf 可用时没有坐标和表格。
- OCR 的文字质量取决于 tesseract 和扫描件；程序报告置信度，不改写文字。
- 在英文论文和合成的中文页面上测试过；从右到左书写的文字不支持。
- 题目里的问题按形式识别（引出问题的一行点名了字段，或条目带问号）。夹在叙述里、不带问号的
  提问识别不到，这时仍按 `NEEDS YOU` 的通用流程填写。程序只查问题点名的标签和词，不理解问题：
  问"哪种方法最好"，它给出问题点名的那张表，不给答案；中文问题没有点名任何编号时，只按约四十
  个常用词的对照表去查英文词。
- 答案里数字的检查只是把数字与论文文本比对：Agent 自己数出或算出的数会被提示一次，保持不变
  即放行；写错的数字如果恰好在论文别处出现过，不会被发现。

## 异常处理

任何情况下都会写出包含 `case_id`、契约全部字段、状态和原因的 `result.json`，不靠猜测补全。

| 情况 | 结果 |
| --- | --- |
| 加密 PDF | 先尝试空口令和 `case.json`、`task.md` 中给出的口令，再尝试案例目录里其他文本文件中明确写着"password: ..."（或"密码""口令"）的口令；打不开则状态 `failed`，原因 `encrypted` |
| 整份 PDF 都读不出（加密、损坏、无文字层且无法 OCR） | 解析字段保持 `null`，`task.md` 的每个问题由程序写上"无法判断"及原因；`finalize` 以状态 `failed` 通过，Agent 不需要也不应当凭记忆补内容 |
| 无文字层的扫描件 | 有 OCR 时逐页识别并标注置信度；没有 OCR 时报告未读页码，状态 `partial` 或 `failed` |
| 图片型表格 | 有 OCR 时识别并标记来源为图片 OCR；否则报告只找到题注 |
| 乱码字体 | 按不可读字符比例判定，转 OCR；无法 OCR 时标为 `garbled_text_layer`，该页文字不可信 |
| 页码错乱 | 印刷页码与 PDF 页序不成固定偏移时报告 `page_number_anomaly`，定位一律使用 PDF 页码 |
| 文件损坏、不是 PDF、空文件、找不到 PDF | 状态 `failed`，写明原因和人工接管的位置 |
| 机器上没有任何 PDF 工具 | 状态 `failed`，写明需要安装什么 |
| 超时 | 程序在自己的时间预算内停止，报告未读到的页，状态 `partial` |

每种情况的处置步骤见 `references/troubleshooting.md`。

## 自查方法

| 方法 | 用途 |
| --- | --- |
| `pt.py doctor` | 确认可用工具 |
| `pt.py selftest` | 已知答案的双栏样例，17 项检查 |
| `pt.py benchmark` | 7 个阅读顺序版式和 21 项结构检查 |
| `pt.py finalize` | 结果是否满足契约，每个问题是否都有答案和依据 |
| `pt.py questions` | 题目中的问题各自对应到解析结果的哪一部分 |
| `pt.py get` | `result.json` 每个字段里实际写了什么 |
| `pt.py show notes` | 解析过程中记下的全部提示，含涉及的编号 |
| `pages/page-NNN.png` | 目视核对栏序和角色 |
| `result.json` 的 `quality` | 词覆盖率、混栏行数、编号连续性 |
| `result.json` 的 `handover` | 应先由人查看的位置，按严重程度排列 |

## 文件清单

```text
SKILL.md                    Agent 入口：步骤、规则、报告的读法
README.md                   本文件
GITHUB_URL.txt              作品的公开链接
scripts/pt.py               命令入口
scripts/papertrace/         解析程序
  cli.py                    命令行
  contract.py, result.py    案例发现、输出契约适配、result.json 的生成与检查
  tasksheet.py              题目中的问题：识别、对应到解析结果、待填的答案文件、答案检查
  pipeline.py               主流程：提取、OCR、版面、角色、结构
  layout.py                 页眉页脚、栏、阅读顺序、行与区块
  formula.py                公式：把分式、上下限、根号、矩阵行接成一行
  classify.py               角色判定及其依据
  tables.py                 表格区域、行列、合并单元格、两级表头
  quality.py                覆盖率、混栏行数、编号自检
  export.py, overlay.py     Markdown、表格文件、页面图
  envprobe.py               探测本机工具
  textnorm.py, ir.py        文本规范化、中间形式
  backends/                 PyMuPDF、pdfminer、poppler、pypdf、OCR、渲染、像素找线；charwords.py 把字符组成词
                            并处理重音、根号、括号、上下标
  minipdf.py, samples.py    标准库 PDF 生成器、已知答案的合成版式
  selftest.py, bench.py     自测、基准
references/                 method.md、output-schema.md、troubleshooting.md、benchmark.md
examples/minimal/           最小示例：案例、任务、命令、示例输出
```

## 维护

- 版本 1.0.0，见 `scripts/papertrace/__init__.py`。
- 项目仓库中的 `tests/` 有七组测试：阅读顺序、结构、公式、输出契约、鲁棒性、后端回退、提交包
  检查，用 `python -m pytest tests -q` 运行。
- 新增后端：在 `backends/` 中写一个返回 `DocData` 的模块，并加入 `backends/__init__.py` 的 `ORDER`。
- 新增可识别的契约字段名：在 `contract.py` 的 `ALIASES` 或 `result.py` 的 `TOKEN_HINTS` 中加一项。
- 问题里新的点名方式（如另一种写法的"表""式"）：在 `tasksheet.py` 的 `_NAMED` 中加一条；中文问题
  要查的英文词：在同一文件的 `_GLOSSARY` 中加一项。
- 新增版式：在 `samples.py` 中加一个返回正确答案的生成函数，再加入测试和 `bench.py`。
- `examples/minimal/result.example.json` 由项目仓库中的 `tools/make_example.py` 从真实运行生成。
