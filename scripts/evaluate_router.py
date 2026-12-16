from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from sklearn.metrics import accuracy_score, confusion_matrix, f1_score

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.finskillkg.graph import DualKnowledgeGraph
from src.finskillkg.ml_router import TrainedSkillRouter
from src.finskillkg.router import route_query
from src.finskillkg.skills import SkillRegistry


def load_cases(path: str | Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows.append(json.loads(line))
    return rows


def save_confusion(
    path: Path,
    labels: list[str],
    actual: list[str],
    predicted: list[str],
) -> None:
    matrix = confusion_matrix(actual, predicted, labels=labels)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["actual/predicted", *labels])
        for label, row in zip(labels, matrix):
            writer.writerow([label, *row.tolist()])


def score(actual: list[str], predicted: list[str]) -> dict:
    return {
        "accuracy": float(accuracy_score(actual, predicted)),
        "macro_f1": float(f1_score(actual, predicted, average="macro")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Rule Router vs trained Router hard-case evaluation"
    )
    parser.add_argument(
        "--dataset",
        default="data/router_hard_cases.jsonl",
    )
    parser.add_argument(
        "--model",
        default="edubridge/artifacts/skill_router.joblib",
    )
    parser.add_argument(
        "--skills",
        default="skills",
    )
    parser.add_argument(
        "--output",
        default="outputs/router_eval",
    )
    args = parser.parse_args()

    cases = load_cases(args.dataset)
    if not cases:
        raise RuntimeError("Router hard-case dataset이 비어 있습니다.")

    registry = SkillRegistry.load(args.skills)
    graph = DualKnowledgeGraph()
    graph.add_skill_registry(registry)

    trained = TrainedSkillRouter(args.model)

    actual = [row["target_skill"] for row in cases]
    rule_pred = [
        route_query(
            row["question"],
            graph,
            registry,
            include_plan=False,
        ).target_skill
        for row in cases
    ]
    trained_pred = [trained.predict(row["question"]) for row in cases]

    labels = sorted(set(actual))
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    rule_score = score(actual, rule_pred)
    trained_score = score(actual, trained_pred)
    summary = {
        "dataset": args.dataset,
        "model": args.model,
        "cases": len(cases),
        "labels": labels,
        "rule_router": rule_score,
        "trained_router": trained_score,
    }
    (output / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    with (output / "cases.csv").open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "id",
                "question",
                "target_skill",
                "rule_prediction",
                "trained_prediction",
                "rule_correct",
                "trained_correct",
            ],
        )
        writer.writeheader()
        for row, rule_value, trained_value in zip(
            cases,
            rule_pred,
            trained_pred,
        ):
            writer.writerow(
                {
                    "id": row["id"],
                    "question": row["question"],
                    "target_skill": row["target_skill"],
                    "rule_prediction": rule_value,
                    "trained_prediction": trained_value,
                    "rule_correct": int(rule_value == row["target_skill"]),
                    "trained_correct": int(trained_value == row["target_skill"]),
                }
            )

    save_confusion(
        output / "rule_confusion_matrix.csv",
        labels,
        actual,
        rule_pred,
    )
    save_confusion(
        output / "trained_confusion_matrix.csv",
        labels,
        actual,
        trained_pred,
    )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"saved: {output}")


if __name__ == "__main__":
    main()
