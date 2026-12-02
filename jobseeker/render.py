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
    "zh": {"summary": "个人简介", "experience": "工作经历", "projects": "项目经历",
           "education": "教育背景", "skills": "专业技能"},
    "en": {"summary": "Summary", "experience": "Experience", "projects": "Projects",
           "education": "Education", "skills": "Skills"},
}


def tex_escape(value) -> str:
    return "".join(_ESCAPES.get(ch, ch) for ch in str(value))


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
    env.filters["tex"] = tex_escape
    return env


def _merge(profile: Profile, tailored_entries) -> list[dict]:
    """公司、职位、时间一律取自档案，AI 只决定顺序和要点文字。"""
    entries = profile.entries()
    merged = []
    for item in tailored_entries:
        source = entries[item.id]
        merged.append({**source.model_dump(exclude={"bullets"}),
                       "bullets": [b.text for b in item.bullets]})
    return merged


def resume_text(profile: Profile, tailored: TailoredResume) -> str:
    """定制后简历的纯文本，用来算关键词覆盖率。"""
    parts = [tailored.summary]
    for section in (tailored.experience, tailored.projects):
        for entry in _merge(profile, section):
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
    context = dict(
        lang=lang,
        h=HEADINGS[lang],
        basics=profile.basics,
        summary=tailored.summary,
        experience=_merge(profile, tailored.experience),
        projects=_merge(profile, tailored.projects),
        education=profile.education,
        skills=tailored.skills,
    )
    tex = tpl.render(cjk=lang == "zh", **context)
    # 英文简历里也可能有中文公司名、校名；有汉字就得加载中文字体，否则会缺字。
    if lang != "zh" and _CJK.search(tex.split("\\begin{document}", 1)[-1]):
        tex = tpl.render(cjk=True, **context)
    return tex


def compile_pdf(tex_path: Path) -> Path | None:
    """依次尝试 tectonic、latexmk、xelatex；都没有就返回 None，保留 .tex。"""
    workdir = tex_path.parent
    if shutil.which("tectonic"):
        command = ["tectonic", "--keep-logs", tex_path.name]
    elif shutil.which("latexmk"):
        command = ["latexmk", "-xelatex", "-interaction=nonstopmode", "-halt-on-error", tex_path.name]
    elif shutil.which("xelatex"):
        command = ["xelatex", "-interaction=nonstopmode", "-halt-on-error", tex_path.name]
    else:
        return None
    result = subprocess.run(command, cwd=workdir, capture_output=True, text=True)
    pdf = tex_path.with_suffix(".pdf")
    if result.returncode != 0 or not pdf.exists():
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-15:])
        raise RuntimeError(f"LaTeX 编译失败：\n{tail}")
    return pdf
