from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import sklearn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.finskillkg.config import LLMConfig
from src.finskillkg.evaluation import (
    SYSTEMS,
    SYSTEM_FULL,
    EvaluationRunner,
    load_evaluation_tasks,
    summarize_results,
    summarize_results_by_task,
)
from src.finskillkg.graph import DualKnowledgeGraph
from src.finskillkg.llm import LLMClient
from src.finskillkg.ml_router import TrainedSkillRouter
from src.finskillkg.normalize import load_financial_csv
from src.finskillkg.skills import SkillRegistry


def main() -> None:
    parser = argparse.ArgumentParser(
        description="FinSKILL-KG final benchmark"
    )
    parser.add_argument("--data", default="data/dart_financials.csv")
    parser.add_argument("--dataset", default="data/evaluation_questions.jsonl")
    parser.add_argument("--skills", default="skills")
    parser.add_argument("--output", default="outputs/evaluation")
    parser.add_argument(
        "--router-model",
        default="edubridge/artifacts/skill_router.joblib",
    )
    parser.add_argument(
        "--require-trained-router",
        action="store_true",
        help="full system 평가 시 학습 Router가 없으면 실패 처리",
    )
    parser.add_argument(
        "--systems",
        nargs="+",
        choices=SYSTEMS,
        default=list(SYSTEMS),
    )
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    frame = load_financial_csv(args.data)
    registry = SkillRegistry.load(args.skills)
    graph = DualKnowledgeGraph()
    graph.add_financial_data(frame)
    graph.add_skill_registry(registry)

    router = None
    if SYSTEM_FULL in args.systems:
        model_path = Path(args.router_model)
        if model_path.exists():
            router = TrainedSkillRouter(model_path)
            print(f"trained router: {model_path}")
        elif args.require_trained_router:
            raise RuntimeError(
                f"학습 Router 모델이 없습니다: {model_path}. "
                "먼저 python edubridge/train.py --epochs 20 을 실행하세요."
            )
        else:
            print(
                "warning: trained router model not found; "
                "full system falls back to rule routing"
            )

    needs_llm = any(
        system in {"llm_only", "llm_financial_kg"}
        for system in args.systems
    )
    llm_client = None
    if needs_llm:
        config = LLMConfig.from_env()
        llm_client = LLMClient(
            config.api_url,
            config.api_key,
            config.model,
            timeout=config.timeout,
        )

    tasks = load_evaluation_tasks(args.dataset)
    available_companies = set(graph.company_names())
    tasks = [
        task
        for task in tasks
        if set(task.companies).issubset(available_companies)
    ]
    if args.limit:
        tasks = tasks[: args.limit]
    if not tasks:
        raise RuntimeError("현재 데이터셋으로 실행 가능한 평가 task가 없습니다.")

    runner = EvaluationRunner(
        graph,
        registry,
        llm_client=llm_client,
        skill_predictor=router.predict if router is not None else None,
    )
    results = runner.run(tasks, systems=tuple(args.systems))
    summary = summarize_results(results)
    by_task = summarize_results_by_task(results)

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    with (output / "results.jsonl").open("w", encoding="utf-8") as handle:
        for item in results:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")
    summary.to_csv(output / "summary.csv", index=False)
    by_task.to_csv(output / "summary_by_task.csv", index=False)

    experiment = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "platform": platform.platform(),
        "pandas": pd.__version__,
        "scikit_learn": sklearn.__version__,
        "data": args.data,
        "dataset": args.dataset,
        "skills": args.skills,
        "router_model": args.router_model if router is not None else None,
        "router_mode": "trained" if router is not None else "rule",
        "systems": args.systems,
        "tasks": len(tasks),
        "git_sha": os.getenv("GITHUB_SHA"),
    }
    (output / "experiment_config.json").write_text(
        json.dumps(experiment, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\nSystem summary")
    print(summary.to_string(index=False))
    print("\nBy task")
    print(by_task.to_string(index=False))
    print(f"saved: {output / 'results.jsonl'}")
    print(f"saved: {output / 'summary.csv'}")
    print(f"saved: {output / 'summary_by_task.csv'}")
    print(f"saved: {output / 'experiment_config.json'}")


if __name__ == "__main__":
    main()
