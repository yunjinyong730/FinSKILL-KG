from __future__ import annotations

import pandas as pd

from src.finskillkg.cohort import load_dart_cohort
from src.finskillkg.evaluation import (
    SYSTEM_FINANCIAL_KG_PYTHON,
    SYSTEM_TRAINED_NO_SKILL,
    SYSTEM_FULL,
    EvaluationRunner,
    EvaluationTask,
    load_evaluation_tasks,
    resolve_expected,
    score_prediction,
)
from src.finskillkg.graph import DualKnowledgeGraph
from src.finskillkg.skills import SkillRegistry


def build_sample_graph() -> tuple[DualKnowledgeGraph, SkillRegistry]:
    frame = pd.read_csv(
        "data/sample_financials.csv",
        dtype={"company_code": str, "source_id": str},
    )
    registry = SkillRegistry.load("skills")
    graph = DualKnowledgeGraph()
    graph.add_financial_data(frame)
    graph.add_skill_registry(registry)
    return graph, registry


def test_dart_cohort_has_15_companies():
    cohort = load_dart_cohort()

    assert len(cohort.companies) == 15
    assert cohort.years == (2023, 2024, 2025)
    assert len({company.name for company in cohort.companies}) == 15


def test_evaluation_dataset_matches_cohort():
    cohort = load_dart_cohort()
    tasks = load_evaluation_tasks("data/evaluation_questions.jsonl")
    company_names = {company.name for company in cohort.companies}

    assert len(tasks) == 60
    assert {task.task_type for task in tasks} == {
        "metric",
        "trend",
        "comparison",
        "risk",
        "summary",
    }
    assert all(set(task.companies).issubset(company_names) for task in tasks)


def test_expected_metric_and_scoring():
    graph, _ = build_sample_graph()
    task = EvaluationTask(
        task_id="sample",
        question="샘플전자 부채비율 알려줘",
        companies=("샘플전자",),
        task_type="metric",
        metric="debt_ratio",
        target_skill="financial_metric_calculation",
    )

    expected = resolve_expected(task, graph)
    value = expected["values"]["value"]
    prediction = {
        "target_skill": "financial_metric_calculation",
        "values": {"value": value},
        "source_ids": expected["source_ids"],
    }
    score = score_prediction(task, expected, prediction)

    assert round(value, 2) == 55.84
    assert score["numeric_accuracy"] == 1.0
    assert score["evidence_f1"] == 1.0
    assert score["skill_accuracy"] == 1.0
    assert score["unsupported_rate"] == 0.0


def test_full_system_evaluation_runs_without_llm():
    graph, registry = build_sample_graph()
    task = EvaluationTask(
        task_id="sample",
        question="샘플전자 부채비율 알려줘",
        companies=("샘플전자",),
        task_type="metric",
        metric="debt_ratio",
        target_skill="financial_metric_calculation",
    )

    result = EvaluationRunner(graph, registry).run_task(task, SYSTEM_FULL)

    assert result["numeric_accuracy"] == 1.0
    assert result["evidence_f1"] == 1.0
    assert result["skill_accuracy"] == 1.0
    assert result["error"] is None



def test_expected_risk_and_summary():
    graph, _ = build_sample_graph()

    risk_task = EvaluationTask(
        task_id="risk",
        question="샘플전자 최근 재무 위험 신호를 알려줘",
        companies=("샘플전자",),
        task_type="risk",
        metric="risk_score",
        target_skill="financial_risk_analysis",
    )
    risk_expected = resolve_expected(risk_task, graph)
    assert "risk_score" in risk_expected["values"]
    assert risk_expected["source_ids"]

    summary_task = EvaluationTask(
        task_id="summary",
        question="샘플전자 최근 재무상태를 전체적으로 정리해줘",
        companies=("샘플전자",),
        task_type="summary",
        metric="summary",
        target_skill="financial_summary_generation",
    )
    summary_expected = resolve_expected(summary_task, graph)
    assert "revenue" in summary_expected["values"]
    assert "debt_ratio" in summary_expected["values"]
    assert summary_expected["source_ids"]


def test_financial_kg_python_baseline_has_no_skill_plan():
    graph, registry = build_sample_graph()
    task = EvaluationTask(
        task_id="sample",
        question="샘플전자 부채비율 알려줘",
        companies=("샘플전자",),
        task_type="metric",
        metric="debt_ratio",
        target_skill="financial_metric_calculation",
    )

    result = EvaluationRunner(graph, registry).run_task(
        task,
        SYSTEM_FINANCIAL_KG_PYTHON,
    )

    assert result["numeric_accuracy"] == 1.0
    assert result["evidence_f1"] == 1.0
    assert result["prediction"]["skill_plan"] == []
    assert result["plan_accuracy"] == 0.0
    assert result["router_mode"] == "rule"



def test_trained_router_ablation_separates_skill_plan():
    graph, registry = build_sample_graph()
    task = EvaluationTask(
        task_id="sample",
        question="샘플전자 부채비율 알려줘",
        companies=("샘플전자",),
        task_type="metric",
        metric="debt_ratio",
        target_skill="financial_metric_calculation",
    )
    predictor = lambda _: "financial_metric_calculation"
    runner = EvaluationRunner(
        graph,
        registry,
        skill_predictor=predictor,
    )

    no_skill = runner.run_task(task, SYSTEM_TRAINED_NO_SKILL)
    full = runner.run_task(task, SYSTEM_FULL)

    assert no_skill["numeric_accuracy"] == 1.0
    assert full["numeric_accuracy"] == 1.0
    assert no_skill["skill_accuracy"] == 1.0
    assert full["skill_accuracy"] == 1.0
    assert no_skill["plan_accuracy"] == 0.0
    assert full["plan_accuracy"] == 1.0
    assert no_skill["prediction"]["skill_plan"] == []
    assert full["prediction"]["skill_plan"] == list(
        registry.plan("financial_metric_calculation")
    )
