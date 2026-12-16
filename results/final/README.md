# Final experiment status

최종 발표와 보고서에 사용할 실험 결과를 고정해서 기록하는 폴더입니다.

## Skill Router

Router는 14,000개의 생성 질의로 학습했습니다.

- Train: 10,000
- Validation: 2,000
- Test: 2,000
- Test Accuracy: 0.8845
- Test Macro F1: 0.8792

생성 데이터 성능만으로 일반화 성능을 판단하지 않기 위해 별도의 사람이 작성한 질문을 사용했습니다.

### Independent human holdout

학습 데이터나 개발용 hard case와 겹치지 않도록 별도로 작성한 50개 질문입니다.

| Router | Accuracy | Macro F1 |
| --- | ---: | ---: |
| Rule Router | 0.560 | 0.570 |
| Trained Router | **0.840** | **0.837** |

클래스별 Accuracy:

| Target SKILL | Rule | Trained |
| --- | ---: | ---: |
| company_comparison | 0.50 | **0.80** |
| financial_metric_calculation | **0.90** | **0.90** |
| financial_risk_analysis | 0.60 | **1.00** |
| financial_summary_generation | 0.50 | **0.90** |
| financial_trend_analysis | 0.30 | **0.60** |

독립 holdout에서 학습 Router가 Rule Router보다 Accuracy 기준 28%p 높았습니다. 다만 trend 유형은 60%로 가장 낮아 최종 오류 분석에서 별도로 다룹니다.

## Pipeline smoke test

sample financial data와 5개 task 유형을 이용해 평가 파이프라인이 끝까지 동작하는지 확인했습니다.

- Financial KG + Python: Numeric 1.0, Evidence 1.0, Skill 1.0, Plan 0.0
- Financial KG + Python + Trained Router: Numeric 1.0, Evidence 1.0, Skill 1.0, Plan 0.0
- FinSKILL-KG Full: Numeric 1.0, Evidence 1.0, Skill 1.0, Plan 1.0

이 결과는 코드 검증용 smoke test이며 최종 OpenDART 성능 결과로 사용하지 않습니다.

## 남은 최종 실험

실제 OpenDART 15개사 데이터와 LLM 설정을 사용해 다음 조건을 비교합니다.

1. LLM Only
2. LLM + Financial KG
3. Financial KG + Python + Rule Router
4. Financial KG + Python + Trained Router
5. FinSKILL-KG Full

평가 지표는 Numerical Accuracy, Evidence F1, Skill Accuracy, Plan Accuracy, Unsupported Value/Source Rate, Latency입니다.

GitHub Actions run: 49713634933
