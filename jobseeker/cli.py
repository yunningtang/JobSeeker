"""命令行入口：match（只打分）、tailor（打分并生成定制简历）、list、mark。"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

from jobseeker import ai, render, tracker
from jobseeker.models import (
    FabricationError,
    JobMatch,
    check_tailored,
    keyword_coverage,
    load_profile,
)


def _read_jd(source: str) -> str:
    text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    if not text.strip():
        raise SystemExit("JD 内容是空的")
    return text


def _slug(*parts: str) -> str:
    joined = "_".join(p for p in parts if p and p.lower() != "unknown")
    return re.sub(r"[^\w一-鿿-]+", "-", joined).strip("-")[:60] or "job"


def _match_report(match: JobMatch) -> str:
    def bullets(items):
        return "\n".join(f"- {i}" for i in items) or "- （无）"

    return (
        f"# {match.company} · {match.title}\n\n"
        f"匹配度：**{match.score}/100**（{match.verdict}）\n\n"
        f"## 对得上的\n{bullets(match.strengths)}\n\n"
        f"## 缺口\n{bullets(match.gaps)}\n\n"
        f"## 硬性要求\n{bullets(match.must_have)}\n\n"
        f"## 加分项\n{bullets(match.nice_to_have)}\n"
    )


def cmd_match(args) -> int:
    profile = load_profile(args.profile)
    match = ai.match_job(profile, _read_jd(args.jd))
    print(_match_report(match))
    return 0


def cmd_tailor(args) -> int:
    profile = load_profile(args.profile)
    jd = _read_jd(args.jd)

    print("分析 JD 并打分…", file=sys.stderr)
    match = ai.match_job(profile, jd)
    print(f"{match.company} · {match.title}：{match.score}/100（{match.verdict}）", file=sys.stderr)
    if match.score < args.min_score and not args.force:
        print(_match_report(match))
        print(f"匹配度低于 {args.min_score}，没有生成简历。想照样生成就加 --force。", file=sys.stderr)
        return 2

    lang = match.language if args.lang == "auto" else args.lang
    print("定制简历…", file=sys.stderr)
    tailored = ai.tailor_resume(profile, jd, match, lang)
    try:
        warnings = check_tailored(profile, tailored)
    except FabricationError as e:
        print(f"AI 的输出没通过事实校验，已丢弃：{e}", file=sys.stderr)
        return 1

    out_dir = Path(args.out) / f"{date.today().isoformat()}_{_slug(match.company, match.title)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path = out_dir / "resume.tex"
    tex_path.write_text(render.render_tex(profile, tailored, lang, args.template), encoding="utf-8")
    (out_dir / "jd.txt").write_text(jd, encoding="utf-8")

    hit, missing = keyword_coverage(match.keywords, render.resume_text(profile, tailored))
    originals = {b.id: b.text for e in profile.entries().values() for b in e.bullets}
    changes = "\n".join(
        f"- `{b.source_id}`\n  - 原文：{originals[b.source_id]}\n  - 改后：{b.text}"
        for section in (tailored.experience, tailored.projects)
        for entry in section
        for b in entry.bullets
    )
    report = (
        _match_report(match)
        + f"\n## 关键词覆盖（{len(hit)}/{len(match.keywords)}）\n"
        + f"- 已覆盖：{', '.join(hit) or '无'}\n- 未覆盖：{', '.join(missing) or '无'}\n"
        + "\n## 需要你确认\n"
        + ("\n".join(f"- {w}" for w in warnings) or "- 没有发现可疑改动")
        + "\n\n## AI 的说明\n"
        + ("\n".join(f"- {n}" for n in tailored.notes) or "- （无）")
        + f"\n\n## 逐条改动\n{changes}\n"
    )
    (out_dir / "report.md").write_text(report, encoding="utf-8")

    pdf = None
    if not args.no_pdf:
        try:
            pdf = render.compile_pdf(tex_path)
        except RuntimeError as e:
            print(e, file=sys.stderr)
        else:
            if pdf is None:
                print("没找到 LaTeX 编译器（tectonic / latexmk / xelatex），只生成了 .tex。", file=sys.stderr)

    record_id = tracker.add(Path(args.tracker), company=match.company, title=match.title,
                            score=match.score, verdict=match.verdict, out_dir=str(out_dir))
    print(f"简历：{pdf or tex_path}")
    print(f"报告：{out_dir / 'report.md'}（关键词 {len(hit)}/{len(match.keywords)}，{len(warnings)} 条待确认）")
    print(f"投递记录编号 {record_id}，投出后运行：jobseeker mark {record_id} applied")
    return 0


def cmd_list(args) -> int:
    rows = tracker.read(Path(args.tracker))
    if not rows:
        print("还没有记录")
        return 0
    for r in rows:
        print(f"{r['id']:>3}  {r['date']}  {r['status']:<9}  {r['score']:>3}  {r['company']} · {r['title']}")
    return 0


def cmd_mark(args) -> int:
    try:
        row = tracker.set_status(Path(args.tracker), args.id, args.status)
    except (KeyError, ValueError) as e:
        print(e.args[0], file=sys.stderr)
        return 1
    print(f"{row['company']} · {row['title']} → {row['status']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobseeker", description="JD 匹配打分与 LaTeX 简历定制")
    parser.add_argument("--profile", default="profile.yaml", help="主档案路径")
    parser.add_argument("--tracker", default="applications.csv", help="投递记录路径")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("match", help="只给 JD 打分")
    p.add_argument("jd", help="JD 文本文件，或用 - 从标准输入读")
    p.set_defaults(func=cmd_match)

    p = sub.add_parser("tailor", help="打分并生成定制简历")
    p.add_argument("jd", help="JD 文本文件，或用 - 从标准输入读")
    p.add_argument("--lang", choices=("auto", "zh", "en"), default="auto", help="简历语言，默认跟随 JD")
    p.add_argument("--out", default="out", help="输出目录")
    p.add_argument("--template", help="自定义 LaTeX 模板")
    p.add_argument("--min-score", type=int, default=50, help="低于这个分数不生成简历")
    p.add_argument("--force", action="store_true", help="无视分数门槛")
    p.add_argument("--no-pdf", action="store_true", help="只生成 .tex")
    p.set_defaults(func=cmd_tailor)

    p = sub.add_parser("list", help="查看投递记录")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("mark", help="更新投递状态")
    p.add_argument("id", type=int)
    p.add_argument("status", choices=tracker.STATUSES)
    p.set_defaults(func=cmd_mark)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ai.AIError as e:
        print(e, file=sys.stderr)
        return 1
    except FileNotFoundError as e:
        print(f"找不到文件：{e.filename}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
