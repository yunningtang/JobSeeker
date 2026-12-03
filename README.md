# JobSeeker

给一份职位描述（JD），自动完成三件事：

1. **匹配打分**：提取 JD 的硬性要求和关键词，对照你的主档案打分，列出缺口。
2. **定制简历**：从主档案里挑最相关的经历，把措辞换成 JD 的说法，生成 LaTeX 简历并编译成 PDF。
3. **投递记录**：每次生成都记进 `applications.csv`，之后更新状态。

中文和英文 JD 都支持，简历语言默认跟随 JD。

## AI 不会替你编经历

主档案 `profile.yaml` 是唯一的事实来源。AI 的每条要点都必须标明改写自档案里的哪一条，程序会校验：

- 引用了档案里不存在的经历或要点：整份输出丢弃。
- 改写后出现原文没有的数字，或技能在档案里找不到：写进报告的"需要你确认"一栏。
- 公司、职位、时间由程序直接从档案里取，AI 改不了。

每次生成的 `report.md` 里有逐条的原文和改后对比，投之前请过一遍。

## 安装

需要 Python 3.10+ 和一个 Claude API Key。

```bash
pip install -e .
export ANTHROPIC_API_KEY=你的key
cp examples/profile.example.yaml profile.yaml   # 然后改成你自己的经历
```

生成 PDF 和验证页数还需要一个 LaTeX 编译器：TeX Live 或 MacTeX（提供 `pdflatex` / `xelatex`），或者 [Tectonic](https://tectonic-typesetting.github.io/)。纯英文简历用 pdfLaTeX 编译，有中文时自动换成 XeLaTeX。没装编译器只输出 `.tex`，可以贴到 Overleaf 里编译，但这样工具没法检查页数。

## 使用

```bash
# 只打分，判断值不值得投
jobseeker match examples/jd.example.txt

# 打分并生成定制简历
jobseeker tailor jd.txt
jobseeker tailor jd.txt --lang en        # 指定简历语言
pbpaste | jobseeker tailor -             # 直接从剪贴板读 JD（macOS）

# 投递记录
jobseeker list
jobseeker mark 3 applied                 # ready / applied / interview / offer / rejected / dropped
```

`tailor` 的输出在 `out/日期_公司_职位/`：

| 文件 | 内容 |
| --- | --- |
| `resume.pdf` / `resume.tex` | 定制后的简历 |
| `report.md` | 匹配分、缺口、关键词覆盖率、待确认项、逐条改动对比 |
| `jd.txt` | JD 原文存档 |

匹配度低于 50 默认不生成简历，用 `--min-score` 调整门槛或 `--force` 跳过。

## 一页限制

简历不会超过一页。每次生成后工具读取实际编译出来的页数，超了就处理：

1. 先把上一版和页数交还给 AI，让它删掉与 JD 关系最弱的内容。
2. 仍然超页，就从要点最多的那段经历末尾逐条删除（每段的要点按相关度排序，最后一条最不重要），直到回到一页。

被删掉的要点会列在 `report.md` 的"篇幅"一栏。需要两页的职位可以用 `--max-pages 2`。

## 主档案怎么写

见 `examples/profile.example.yaml`。把所有经历都写进去，不用考虑一页纸的限制，篇幅由工具按职位取舍。要点写得越具体（技术名、数字、结果），可供匹配的素材越多。中英文都可以，投另一种语言的职位时会翻译；公司名、校名、职位名保持你写的原样。

几个写法：

- 要点里可以用 `[文字](网址)` 写链接，用 `**文字**` 加粗。
- 项目可以加 `link`（`label` 和 `url`），右侧会显示链接而不是时间。
- 工作经历在简历上保持档案里的先后顺序，所以请按时间倒序写；项目的顺序由 AI 按相关度排。

## 简历版式

版式在 `jobseeker/templates/resume.tex.j2`：Letter 纸、9pt、Charter 字体，各栏依次是教育、经历、项目、技能。占位符是 `\VAR{...}` 和 `\BLOCK{...}`，其余就是普通 LaTeX，间距和字号直接改。想用另一套版式，复制一份改好后用 `--template 你的模板.tex.j2` 指定。

## 不做的事

不做自动投递。Boss 直聘、LinkedIn 等平台的条款禁止自动化操作，封号风险高。这个工具把简历准备好，最后一步由你自己点。

## 开发

```bash
pip install -e ".[dev]"
pytest
```

默认模型是 `claude-opus-5-5`，可以用环境变量 `JOBSEEKER_MODEL` 更换。
