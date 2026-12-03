"""两次 Claude 调用：JD 匹配打分、按 JD 定制简历。输出都用结构化格式约束。"""

from __future__ import annotations

import os
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from jobseeker.models import JobMatch, Profile, TailoredResume

MODEL = os.environ.get("JOBSEEKER_MODEL", "claude-opus-5-5")
FALLBACK_BETA = "server-side-fallback-2026-07-01"

T = TypeVar("T", bound=BaseModel)

MATCH_SYSTEM = """你是一名资深招聘顾问。给你一份候选人的主档案（YAML）和一份职位描述（JD），请：
1. 提取 JD 的公司、职位、硬性要求、加分项，以及简历筛选系统可能匹配的关键词（保留 JD 原文写法）。
2. 只依据档案里写明的内容评估匹配度。档案没写的能力一律算作缺口，不要替候选人推测。
3. 打分标准：80 以上表示硬性要求基本满足；60-79 表示有明显缺口但值得一试；60 以下建议跳过。verdict 依次对应 apply、stretch、skip。
strengths 和 gaps 用 JD 的语言书写。"""

TAILOR_SYSTEM = """你是一名简历顾问。根据 JD 和匹配分析，从候选人的主档案里挑选并改写内容，生成一份针对该职位的简历。

主档案是唯一的事实来源，这一点没有例外：招聘方会在面试里追问简历上的每一句话，任何档案里没有的经历、技术、数字都会让候选人当场出问题。所以：
- 每条要点必须改写自档案里某一条已有要点，并在 source_id 里标明来源。不得新增事实，不得改动或新增数字。
- 可以做的事：挑出与 JD 最相关的经历和要点并排在前面；删掉不相关的；把措辞换成 JD 里的说法（前提是意思等价，比如档案写"容器化部署"而 JD 写 Kubernetes，只有档案明确提到 Kubernetes 时才能用这个词）；把动词和成果提到句首。
- 技能列表只能从档案的技能和要点里出现过的技术中选，按与 JD 的相关度重新排序和分组。
- JD 要求而档案无法支撑的点，不要硬塞进简历，写进 notes 告诉候选人。

简历必须排在一页 Letter 纸内，这是硬性限制，超出的部分会被程序从末尾删掉。版面大约容纳 18 条要点，每条不超过两行（英文约 230 个字符，中文约 110 个字）。通常 3-4 段经历、每段 2-4 条要点，项目 1-2 个。宁可少而精，不要写满。
每段经历和项目里，要点按与 JD 的相关度从高到低排列，最不重要的放最后。
经历的公司、职位、时间由程序从档案里取并按档案里的顺序排列，你只需要给出 id 和要点；项目的先后顺序由你按相关度决定。
档案要点里形如 [文字](网址) 的链接请原样保留。个人简介不出现在简历上，不用写。
全部内容用指定的目标语言书写；档案是另一种语言时请翻译，专有名词和技术名词保持原文。"""


class AIError(RuntimeError):
    pass


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def _ask(system: str, user: str, schema: type[T], client: anthropic.Anthropic | None = None) -> T:
    client = client or _client()
    try:
        response = client.beta.messages.parse(
            model=MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
            output_config={"effort": "high"},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
    except TypeError as e:
        # SDK 在完全找不到凭据时抛的是 TypeError，而不是 API 错误。
        if "authentication" not in str(e):
            raise
        raise AIError("没找到 Claude API 凭据：请设置 ANTHROPIC_API_KEY 或运行 ant auth login") from e
    except anthropic.AuthenticationError as e:
        raise AIError("Claude API 认证失败：请设置 ANTHROPIC_API_KEY 或运行 ant auth login") from e
    except anthropic.RateLimitError as e:
        raise AIError("触发了 Claude API 限流，稍后重试") from e
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude API 返回错误 {e.status_code}：{e.message}") from e
    except anthropic.APIConnectionError as e:
        raise AIError(f"连不上 Claude API：{e}") from e

    if response.stop_reason == "refusal":
        raise AIError("模型拒绝了这次请求")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise AIError(f"模型输出不完整（stop_reason={response.stop_reason}）")
    return response.parsed_output


def _profile_yaml(profile: Profile) -> str:
    import yaml

    return yaml.safe_dump(profile.model_dump(), allow_unicode=True, sort_keys=False)


def match_job(profile: Profile, jd: str, client=None) -> JobMatch:
    user = f"<profile>\n{_profile_yaml(profile)}</profile>\n\n<jd>\n{jd}\n</jd>"
    return _ask(MATCH_SYSTEM, user, JobMatch, client)


def tailor_resume(
    profile: Profile, jd: str, match: JobMatch, lang: str, client=None,
    previous: TailoredResume | None = None, pages: int | None = None,
) -> TailoredResume:
    language = {"zh": "简体中文", "en": "English"}[lang]
    user = (
        f"<profile>\n{_profile_yaml(profile)}</profile>\n\n"
        f"<jd>\n{jd}\n</jd>\n\n"
        f"<analysis>\n{match.model_dump_json(indent=2)}\n</analysis>\n\n"
        f"目标语言：{language}"
    )
    if previous is not None:
        user += (
            f"\n\n<previous>\n{previous.model_dump_json(indent=2)}\n</previous>\n\n"
            f"上面是你的上一版，实际排版出来是 {pages} 页，超出了一页。请在它的基础上删减："
            "去掉与 JD 关系最弱的要点或项目，把啰嗦的句子压短，直到确定能排进一页。"
        )
    return _ask(TAILOR_SYSTEM, user, TailoredResume, client)
