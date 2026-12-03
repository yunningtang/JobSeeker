"""把定制方案和主档案合成 LaTeX，并在本机有编译器时编译成 PDF。"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import jinja2

from jobseeker.models import Profile, TailoredResume

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}

_CJK = re.compile(r"[\u3400-\u9fff]")

HEADINGS = {
    "zh": {"education": "教育背景", "experience": "工作经历", "projects": "项目经历",
           "skills": "技能"},
    "en": {"education": "EDUCATION", "experience": "EXPERIENCE", "projects": "PROJECTS",
           "skills": "SKILLS AND INTERESTS"},
}

_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")


def tex_escape(value) -> str:
    return "".join(_ESCAPES.get(ch, ch) for ch in str(value))


def _url(value: str) -> str:
    return value.replace("%", r"\%").replace("#", r"\#")


_BOLD = re.compile(r"\*\*(.+?)\*\*")


def tex_rich(value) -> str:
    """转义文本，并把 [文字](网址) 变成链接、**文字** 变成粗体。"""
    return _BOLD.sub(r"\\textbf{\1}", _links(value))


def _links(value) -> str:
    text, out, last = str(value), [], 0
    for m in _LINK.finditer(text):
        out.append(tex_escape(text[last:m.start()]))
        out.append(rf"\href{{{_url(m.group(2))}}}{{{tex_escape(m.group(1))}}}")
        last = m.end()
    out.append(tex_escape(text[last:]))
    return "".join(out)


def _env(template_dir: Path) -> jinja2.Environment:
    # LaTeX 满篇花括号和百分号，所以换一套不冲突的定界符。
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(template_dir),
        block_start_string=r"\BLOCK{",
        block_end_string="}",
        variable_start_string=r"\VAR{",
        variable_end_string="}",
        comment_start_string=r"\#{",
        comment_end_string="}",
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
        undefined=jinja2.StrictUndefined,
    )
    env.filters["tex"] = tex_rich
    env.filters["url"] = _url
    env.filters["tel"] = lambda v: re.sub(r"[^\d+]", "", str(v))
    return env


def _dates(start: str, end: str) -> str:
    return " – ".join(x for x in (start, end) if x)


def _merge(profile: Profile, tailored_entries, keep_profile_order: bool = False) -> list[dict]:
    """公司、职位、时间一律取自档案，AI 只决定取舍和要点文字。"""
    entries = profile.entries()
    items = list(tailored_entries)
    if keep_profile_order:
        order = list(entries)
        items.sort(key=lambda item: order.index(item.id))
    merged = []
    for item in items:
        source = entries[item.id]
        merged.append({**source.model_dump(exclude={"bullets"}),
                       "dates": _dates(source.start, source.end),
                       "bullets": [b.text for b in item.bullets]})
    return merged


def _context(profile: Profile, tailored: TailoredResume) -> dict:
    return dict(
        basics=profile.basics,
        # 工作经历保持档案里的时间顺序，项目按相关度排。
        experience=_merge(profile, tailored.experience, keep_profile_order=True),
        projects=_merge(profile, tailored.projects),
        education=[{**e.model_dump(), "dates": _dates(e.start, e.end)} for e in profile.education],
        skills=tailored.skills,
    )


def resume_text(profile: Profile, tailored: TailoredResume) -> str:
    """定制后简历的纯文本，用来算关键词覆盖率。"""
    ctx = _context(profile, tailored)
    parts = []
    for entry in [*ctx["experience"], *ctx["projects"]]:
        parts += [entry["org"], entry["title"], *entry["bullets"]]
    for group in tailored.skills:
        parts += group.items
    for edu in profile.education:
        parts += [edu.school, edu.degree, *edu.details]
    return "\n".join(parts)


def render_tex(
    profile: Profile, tailored: TailoredResume, lang: str, template: str | Path | None = None
) -> str:
    path = Path(template) if template else TEMPLATE_DIR / "resume.tex.j2"
    tpl = _env(path.parent).get_template(path.name)
    context = dict(lang=lang, h=HEADINGS[lang], **_context(profile, tailored))
    tex = tpl.render(cjk=lang == "zh", **context)
    # 英文简历里也可能有中文公司名、校名；有汉字就得加载中文字体，否则会缺字。
    if lang != "zh" and _CJK.search(tex.split("\\begin{document}", 1)[-1]):
        tex = tpl.render(cjk=True, **context)
    return tex


_PAGES = re.compile(r"Output written on .*?\((\d+) pages?", re.S)


def _engines(needs_xetex: bool) -> list[list[str]]:
    """能用的编译命令，按优先级排。纯英文走 pdflatex（模板原本的字体），有中文走 XeLaTeX。"""
    flags = ["-interaction=nonstopmode", "-halt-on-error"]
    table = {
        "pdflatex": ["pdflatex", *flags],
        "xelatex": ["xelatex", *flags],
        "tectonic": ["tectonic", "--keep-logs"],
    }
    order = ["xelatex", "tectonic"] if needs_xetex else ["pdflatex", "xelatex", "tectonic"]
    return [table[name] for name in order if shutil.which(name)]


def compile_pdf(tex_path: Path) -> tuple[Path, int | None] | None:
    """编译成 PDF，返回 (路径, 页数)；本机没有编译器时返回 None，保留 .tex。

    pdflatex 遇到字体里没有的字符会失败，这时自动换下一个引擎重试。
    """
    workdir, pdf, log = tex_path.parent, tex_path.with_suffix(".pdf"), tex_path.with_suffix(".log")
    commands = _engines("{ctex}" in tex_path.read_text(encoding="utf-8"))
    if not commands:
        return None
    failure = ""
    for command in commands:
        for stale in (pdf, log, tex_path.with_suffix(".aux"), tex_path.with_suffix(".out")):
            stale.unlink(missing_ok=True)
        # 跑两遍：paracol 和书签要靠第二遍读 .aux 才能定位准。
        runs = 1 if command[0] == "tectonic" else 2
        for _ in range(runs):
            result = subprocess.run([*command, tex_path.name], cwd=workdir,
                                    capture_output=True, text=True, errors="replace")
            if result.returncode != 0:
                break
        if result.returncode == 0 and pdf.exists():
            found = _PAGES.search(log.read_text(errors="replace")) if log.exists() else None
            return pdf, int(found.group(1)) if found else None
        failure = "\n".join((result.stdout + result.stderr).splitlines()[-15:])
    raise RuntimeError(f"LaTeX 编译失败：\n{failure}")
