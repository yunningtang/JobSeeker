"""数据结构：主档案（你写的事实）与 AI 的两种输出（匹配报告、定制方案）。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator


# ---------- 主档案：唯一的事实来源 ----------
class Link(BaseModel):
    label: str
    url: str


class Bullet(BaseModel):
    id: str
    text: str


class Entry(BaseModel):
    """一段工作经历或一个项目。"""

    id: str
    org: str
    title: str = ""
    location: str = ""
    start: str = ""
    end: str = ""
    link: Link | None = None  # 项目可以用链接代替时间，显示在右侧
    bullets: list[Bullet] = []


class Education(BaseModel):
    school: str
    degree: str = ""
    start: str = ""
    end: str = ""
    details: list[str] = []


class SkillGroup(BaseModel):
    category: str
    items: list[str]


class Basics(BaseModel):
    name: str
    email: str = ""
    phone: str = ""
    location: str = ""
    links: list[Link] = []


class Profile(BaseModel):
    basics: Basics
    summary: str = ""
    education: list[Education] = []
    experience: list[Entry] = []
    projects: list[Entry] = []
    skills: list[SkillGroup] = []

    @model_validator(mode="before")
    @classmethod
    def _assign_ids(cls, data):
        """YAML 里要点可以直接写字符串，id 自动补成 exp1.2 这种形式。"""
        if not isinstance(data, dict):
            return data
        for section, prefix in (("experience", "exp"), ("projects", "proj")):
            for i, entry in enumerate(data.get(section) or [], 1):
                if not isinstance(entry, dict):
                    continue
                entry.setdefault("id", f"{prefix}{i}")
                fixed = []
                for j, bullet in enumerate(entry.get("bullets") or [], 1):
                    if isinstance(bullet, str):
                        bullet = {"text": bullet}
                    bullet.setdefault("id", f"{entry['id']}.{j}")
                    fixed.append(bullet)
                entry["bullets"] = fixed
        return data

    def entries(self) -> dict[str, Entry]:
        return {e.id: e for e in [*self.experience, *self.projects]}

    def all_text(self) -> str:
        parts = [self.summary]
        for e in self.entries().values():
            parts += [e.org, e.title, *(b.text for b in e.bullets)]
        for edu in self.education:
            parts += [edu.school, edu.degree, *edu.details]
        for group in self.skills:
            parts += group.items
        return "\n".join(parts)


def load_profile(path: str | Path) -> Profile:
    return Profile.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


# ---------- AI 输出 ----------
class JobMatch(BaseModel):
    company: str = Field(description="公司名；JD 里没有就写 unknown")
    title: str = Field(description="职位名")
    language: Literal["zh", "en"] = Field(description="JD 的主要语言")
    must_have: list[str] = Field(description="硬性要求")
    nice_to_have: list[str] = Field(description="加分项")
    keywords: list[str] = Field(description="筛选系统可能匹配的关键词，保留 JD 原文写法，10-25 个")
    score: int = Field(description="候选人与职位的匹配度，0-100 的整数")
    strengths: list[str] = Field(description="候选人档案里与 JD 对得上的点")
    gaps: list[str] = Field(description="JD 要求而档案里没有证据的点")
    verdict: Literal["apply", "stretch", "skip"]


class TailoredBullet(BaseModel):
    source_id: str = Field(description="改写自主档案里的哪条要点，必须是已有的 id")
    text: str


class TailoredEntry(BaseModel):
    id: str = Field(description="主档案里经历或项目的 id")
    bullets: list[TailoredBullet]


class TailoredResume(BaseModel):
    experience: list[TailoredEntry]
    projects: list[TailoredEntry]
    skills: list[SkillGroup]
    notes: list[str] = Field(description="给候选人看的说明：改了什么、哪些 JD 要求没法覆盖")


# ---------- 防编造校验 ----------
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


class FabricationError(ValueError):
    pass


def check_tailored(profile: Profile, tailored: TailoredResume) -> list[str]:
    """结构性问题直接报错；可疑但不确定的（新数字、新技能）作为警告返回。"""
    entries = profile.entries()
    experience_ids = {e.id for e in profile.experience}
    project_ids = {e.id for e in profile.projects}
    warnings: list[str] = []

    for section, allowed in (("experience", experience_ids), ("projects", project_ids)):
        for item in getattr(tailored, section):
            if item.id not in allowed:
                raise FabricationError(f"{section} 里出现了档案中不存在的 id：{item.id}")
            sources = {b.id: b.text for b in entries[item.id].bullets}
            for bullet in item.bullets:
                if bullet.source_id not in sources:
                    raise FabricationError(
                        f"{item.id} 的要点引用了不存在的来源：{bullet.source_id}"
                    )
                known = set(_NUMBER.findall(sources[bullet.source_id]))
                extra = [n for n in _NUMBER.findall(bullet.text) if n not in known]
                if extra:
                    warnings.append(
                        f"{bullet.source_id} 改写后出现了原文没有的数字 {', '.join(extra)}：{bullet.text}"
                    )

    haystack = profile.all_text().casefold()
    for group in tailored.skills:
        for skill in group.items:
            if skill.casefold() not in haystack:
                warnings.append(f"技能「{skill}」在主档案里找不到原文，请确认你确实掌握")
    return warnings


def drop_one_bullet(tailored: TailoredResume) -> str | None:
    """删掉一条最不重要的要点，用于把简历压回一页；没东西可删时返回 None。

    每段经历里的要点按相关度排序，所以删的是要点最多那一段的最后一条；
    一样多时先删靠后的，项目排在经历后面所以先动项目。
    """
    entries = [*tailored.experience, *tailored.projects]
    candidates = [e for e in entries if e.bullets]
    if not candidates:
        return None
    target = max(reversed(candidates), key=lambda e: len(e.bullets))
    removed = target.bullets.pop()
    if not target.bullets and target in tailored.projects:
        tailored.projects.remove(target)
    return f"{removed.source_id}：{removed.text}"


def keyword_coverage(keywords: list[str], text: str) -> tuple[list[str], list[str]]:
    lowered = text.casefold()
    hit = [k for k in keywords if k.casefold() in lowered]
    return hit, [k for k in keywords if k not in hit]
