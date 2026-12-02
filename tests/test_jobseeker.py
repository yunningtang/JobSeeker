import shutil
from pathlib import Path

import pytest

from jobseeker import ai, cli, render, tracker
from jobseeker.models import (
    FabricationError,
    JobMatch,
    SkillGroup,
    TailoredBullet,
    TailoredEntry,
    TailoredResume,
    check_tailored,
    keyword_coverage,
    load_profile,
)

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / "examples" / "profile.example.yaml"
JD = ROOT / "examples" / "jd.example.txt"


@pytest.fixture
def profile():
    return load_profile(PROFILE)


def make_tailored(**overrides) -> TailoredResume:
    data = dict(
        summary="Backend engineer with 5 years of experience in high-throughput systems.",
        experience=[
            TailoredEntry(id="exp1", bullets=[
                TailoredBullet(source_id="exp1.2", text="Designed a Kafka-based async ordering pipeline handling 3 万 QPS peak & 100% uptime_"),
                TailoredBullet(source_id="exp1.1", text="Split a monolith into 6 Go microservices, cutting P99 latency from 800ms to 120ms"),
            ]),
        ],
        projects=[TailoredEntry(id="proj1", bullets=[])],
        skills=[SkillGroup(category="Languages", items=["Go", "Python"])],
        notes=["No payments experience in profile."],
    )
    data.update(overrides)
    return TailoredResume(**data)


MATCH = JobMatch(
    company="Acme Payments", title="Senior Backend Engineer", language="en",
    must_have=["Go"], nice_to_have=["AWS"], keywords=["Go", "Kafka", "Terraform"],
    score=78, strengths=["Go microservices"], gaps=["payments"], verdict="stretch",
)


def test_ids_are_assigned(profile):
    assert [e.id for e in profile.experience] == ["exp1", "exp2"]
    assert profile.experience[0].bullets[1].id == "exp1.2"
    assert profile.projects[0].bullets[0].id == "proj1.1"


def test_check_flags_new_numbers_and_skills(profile):
    tailored = make_tailored(skills=[SkillGroup(category="x", items=["Go", "Terraform"])])
    warnings = check_tailored(profile, tailored)
    assert any("100" in w for w in warnings)          # 原文没有 100
    assert any("Terraform" in w for w in warnings)
    assert not any("「Go」" in w for w in warnings)


@pytest.mark.parametrize("bad", [
    dict(experience=[TailoredEntry(id="exp9", bullets=[])]),
    dict(experience=[TailoredEntry(id="exp1", bullets=[TailoredBullet(source_id="exp2.1", text="x")])]),
    dict(projects=[TailoredEntry(id="exp1", bullets=[])]),
])
def test_check_rejects_unknown_sources(profile, bad):
    with pytest.raises(FabricationError):
        check_tailored(profile, make_tailored(**bad))


def test_keyword_coverage():
    hit, missing = keyword_coverage(["Go", "kafka", "AWS"], "Built Kafka pipelines in Go")
    assert hit == ["Go", "kafka"] and missing == ["AWS"]


def test_render_escapes_and_uses_profile_facts(profile):
    tex = render.render_tex(profile, make_tailored(), "en")
    assert r"QPS peak \& 100\% uptime\_" in tex
    assert "某电商公司" in tex and "2021.07" in tex   # 公司和时间来自档案
    assert tex.index("Kafka-based") < tex.index("Split a monolith")  # 顺序由 AI 决定
    assert "ctex" in tex                              # 英文简历里有中文公司名，仍需中文字体
    assert "ctex" in render.render_tex(profile, make_tailored(), "zh")
    assert r"\BLOCK" not in tex and r"\VAR" not in tex


def test_tracker_roundtrip(tmp_path):
    path = tmp_path / "apps.csv"
    assert tracker.add(path, company="A", title="T", score=80, verdict="apply", out_dir="x") == 1
    assert tracker.add(path, company="B", title="T", score=60, verdict="stretch", out_dir="y") == 2
    assert tracker.set_status(path, 2, "applied")["status"] == "applied"
    assert [r["status"] for r in tracker.read(path)] == ["ready", "applied"]
    with pytest.raises(KeyError):
        tracker.set_status(path, 9, "applied")


def run_tailor(tmp_path, monkeypatch, tailored, *extra):
    monkeypatch.setattr(ai, "match_job", lambda profile, jd: MATCH)
    monkeypatch.setattr(ai, "tailor_resume", lambda profile, jd, match, lang: tailored)
    return cli.main(["--profile", str(PROFILE), "--tracker", str(tmp_path / "apps.csv"),
                     "tailor", str(JD), "--out", str(tmp_path / "out"), *extra])


def test_cli_tailor_writes_outputs(tmp_path, monkeypatch):
    assert run_tailor(tmp_path, monkeypatch, make_tailored(), "--no-pdf") == 0
    (out_dir,) = (tmp_path / "out").iterdir()
    assert out_dir.name.endswith("Acme-Payments_Senior-Backend-Engineer")
    report = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "关键词覆盖（2/3）" in report and "Terraform" in report
    assert "原文：设计基于 Kafka" in report
    assert (out_dir / "resume.tex").exists()
    assert tracker.read(tmp_path / "apps.csv")[0]["company"] == "Acme Payments"


def test_cli_tailor_discards_fabrication(tmp_path, monkeypatch):
    bad = make_tailored(experience=[TailoredEntry(id="nope", bullets=[])])
    assert run_tailor(tmp_path, monkeypatch, bad, "--no-pdf") == 1
    assert not (tmp_path / "apps.csv").exists()


def test_cli_min_score_gate(tmp_path, monkeypatch):
    assert run_tailor(tmp_path, monkeypatch, make_tailored(), "--no-pdf", "--min-score", "90") == 2
    assert not (tmp_path / "out").exists()


@pytest.mark.skipif(not any(shutil.which(c) for c in ("tectonic", "latexmk", "xelatex")),
                    reason="没有 LaTeX 编译器")
@pytest.mark.parametrize("lang", ["en", "zh"])
def test_compile_pdf(tmp_path, profile, lang):
    tex = tmp_path / "resume.tex"
    tex.write_text(render.render_tex(profile, make_tailored(), lang), encoding="utf-8")
    pdf = render.compile_pdf(tex)
    assert pdf and pdf.stat().st_size > 5000
