from __future__ import annotations

from dataclasses import dataclass
import re

from .graph import DualKnowledgeGraph
from .skills import SkillRegistry


SKILL_TO_INTENT = {
    "financial_metric_calculation": "metric",
    "financial_trend_analysis": "trend",
    "financial_risk_analysis": "risk",
    "company_comparison": "comparison",
    "financial_summary_generation": "summary",
}


METRIC_QUERY_MAP = [
    ("부채비율", "debt_ratio"),
    ("영업이익률", "operating_margin"),
    ("매출성장률", "revenue_growth"),
    ("성장률", "revenue_growth"),
    ("roa", "roa"),
    ("총자산이익률", "roa"),
    ("자산 대비 순이익 비율", "roa"),
    ("roe", "roe"),
    ("자기자본이익률", "roe"),
    ("영업이익", "operating_income"),
    ("당기순이익", "net_income"),
    ("순이익", "net_income"),
    ("매출", "revenue"),
    ("자산", "assets"),
    ("부채", "liabilities"),
    ("자본", "equity"),
]


@dataclass(frozen=True)
class QueryRoute:
    intent: str
    target_skill: str
    companies: tuple[str, ...]
    metric: str | None
    years: tuple[int, ...]
    plan: tuple[str, ...]


def _find_companies(query: str, graph: DualKnowledgeGraph) -> tuple[str, ...]:
    query_lower = query.lower()
    found = []
    for name in graph.company_names():
        position = query_lower.find(name.lower())
        if position >= 0:
            found.append((position, name))
    found.sort(key=lambda item: item[0])
    return tuple(name for _, name in found)


def _find_years(query: str) -> tuple[int, ...]:
    return tuple(int(value) for value in re.findall(r"(20\d{2})", query))


def _find_metric(query: str) -> str | None:
    query_lower = query.lower()
    for keyword, metric in METRIC_QUERY_MAP:
        if keyword in query_lower:
            return metric
    return None


def route_query(
    query: str,
    graph: DualKnowledgeGraph,
    registry: SkillRegistry,
    target_skill: str | None = None,
    include_plan: bool = True,
) -> QueryRoute:
    text = query.lower()
    companies = _find_companies(query, graph)
    metric = _find_metric(query)
    years = _find_years(query)

    if target_skill is not None:
        if target_skill not in SKILL_TO_INTENT:
            raise ValueError(f"지원하지 않는 target skill입니다: {target_skill}")
        skill = target_skill
        intent = SKILL_TO_INTENT[skill]
    else:
        comparison_words = ["비교", "vs", "차이", "나란히"]
        trend_words = [
            "추세",
            "변화",
            "최근",
            "증가",
            "감소",
            "성장",
            "흐름",
            "움직",
            "방향",
            "낮아지",
            "높아지",
        ]
        risk_words = ["위험", "리스크", "건전", "안정", "악화", "나빠"]
        summary_words = ["재무상태", "전체 분석", "종합", "요약", "전반", "브리핑"]

        is_comparison = (
            any(word in text for word in comparison_words)
            or ("대비" in text and len(companies) >= 2)
            or (
                len(companies) >= 2
                and any(word in text for word in ["중", "둘", "두 회사"])
            )
        )
        if is_comparison:
            intent = "comparison"
            skill = "company_comparison"
        elif any(word in text for word in summary_words):
            intent = "summary"
            skill = "financial_summary_generation"
        elif metric is not None and any(word in text for word in trend_words):
            intent = "trend"
            skill = "financial_trend_analysis"
        elif any(word in text for word in risk_words):
            intent = "risk"
            skill = "financial_risk_analysis"
        elif metric is not None:
            intent = "metric"
            skill = "financial_metric_calculation"
        elif any(word in text for word in trend_words):
            intent = "trend"
            skill = "financial_trend_analysis"
        else:
            intent = "summary"
            skill = "financial_summary_generation"

    return QueryRoute(
        intent=intent,
        target_skill=skill,
        companies=companies,
        metric=metric,
        years=years,
        plan=tuple(registry.plan(skill)) if include_plan else tuple(),
    )
