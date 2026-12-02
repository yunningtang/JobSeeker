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

生成 PDF 还需要一个 LaTeX 编译器，任选其一：[Tectonic](https://tectonic-typesetting.github.io/)（最省事，单个可执行文件）、TeX Live 或 MacTeX（提供 `xelatex` / `latexmk`）。没装的话只输出 `.tex`，可以贴到 Overleaf 里编译（编译器选 XeLaTeX）。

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

## 主档案怎么写

见 `examples/profile.example.yaml`。把所有经历都写进去，不用考虑一页纸的限制，篇幅由 AI 按职位取舍。要点写得越具体（技术名、数字、结果），可供匹配的素材越多。中英文都可以，投另一种语言的职位时会翻译；公司名、校名、职位名保持你写的原样。

## 换简历版式

模板是 `jobseeker/templates/resume.tex.j2`，用 `\VAR{...}` 和 `\BLOCK{...}` 作为占位符。复制一份改成你现有的 LaTeX 简历样式，再用 `--template 你的模板.tex.j2` 指定即可。

## 不做的事

不做自动投递。Boss 直聘、LinkedIn 等平台的条款禁止自动化操作，封号风险高。这个工具把简历准备好，最后一步由你自己点。

## 开发

```bash
pip install -e ".[dev]"
pytest
```

默认模型是 `claude-opus-5-5`，可以用环境变量 `JOBSEEKER_MODEL` 更换。
