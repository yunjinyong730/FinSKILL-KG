from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.finskillkg.normalize import normalize_dart_records


HF_BASE = (
    "https://huggingface.co/datasets/eddmpython/dartlab-data/"
    "resolve/main/dart/finance"
)


def main() -> None:
    config = yaml.safe_load(
        Path("config/dart_companies.yaml").read_text(encoding="utf-8")
    )
    companies = config["companies"]
    years = [int(year) for year in config["years"]]

    frames: list[pd.DataFrame] = []
    collected: list[dict] = []

    for company in companies:
        name = str(company["name"])
        ticker = str(company["ticker"]).zfill(6)
        url = f"{HF_BASE}/{ticker}.parquet"

        print(f"[load] {name} {ticker}: {url}", flush=True)
        raw = pd.read_parquet(url)
        print(
            f"[schema] {ticker}: rows={len(raw)} columns={list(raw.columns)}",
            flush=True,
        )

        # DartLab's finance parquet mirrors OpenDART fnlttSinglAcntAll fields.
        if "stock_code" in raw.columns:
            raw["stock_code"] = raw["stock_code"].astype(str).str.zfill(6)

        for year in years:
            base = raw.copy()
            if "bsns_year" in base.columns:
                base = base[
                    pd.to_numeric(base["bsns_year"], errors="coerce") == year
                ]
            elif "year" in base.columns:
                base = base[
                    pd.to_numeric(base["year"], errors="coerce") == year
                ]
            else:
                raise RuntimeError(
                    f"{ticker}: no bsns_year/year column: {list(raw.columns)}"
                )

            if "reprt_code" in base.columns:
                report_code = base["reprt_code"].astype(str).str.strip()
                annual = base[report_code == "11011"]
                if not annual.empty:
                    base = annual

            if base.empty:
                print(f"[skip] {name} {year}: no annual records", flush=True)
                continue

            chosen_fs = "CFS"
            if "fs_div" in base.columns:
                fs = base["fs_div"].astype(str).str.upper().str.strip()
                cfs = base[fs == "CFS"]
                ofs = base[fs == "OFS"]
                if not cfs.empty:
                    selected = cfs
                    chosen_fs = "CFS"
                elif not ofs.empty:
                    selected = ofs
                    chosen_fs = "OFS"
                else:
                    selected = base
                    chosen_fs = "UNKNOWN"
            else:
                selected = base
                chosen_fs = "UNKNOWN"

            records = selected.to_dict("records")
            code = ticker
            for key in ("corp_code", "corpCode"):
                if key in selected.columns:
                    values = selected[key].dropna().astype(str).str.strip()
                    if not values.empty:
                        code = values.iloc[0]
                        break

            normalized = normalize_dart_records(
                records,
                company_code=code,
                company_name=name,
                year=year,
                default_source_id=f"{ticker}-{year}-11011",
            )
            if normalized.empty:
                print(
                    f"[skip] {name} {year}: no supported normalized metrics",
                    flush=True,
                )
                continue

            normalized["fs_div"] = chosen_fs
            frames.append(normalized)
            collected.append(
                {
                    "company_name": name,
                    "ticker": ticker,
                    "company_code": code,
                    "year": year,
                    "fs_div": chosen_fs,
                    "metrics": sorted(normalized["metric"].tolist()),
                    "rows": int(len(normalized)),
                }
            )
            print(
                f"[ok] {name} {year}: {len(normalized)} metrics ({chosen_fs}) "
                f"{sorted(normalized['metric'].tolist())}",
                flush=True,
            )

    if not frames:
        raise RuntimeError("No financial facts reconstructed from DartLab.")

    result = pd.concat(frames, ignore_index=True)
    result = result.sort_values(
        ["company_name", "year", "metric"]
    ).reset_index(drop=True)

    duplicated = result.duplicated(
        ["company_name", "year", "metric"], keep=False
    )
    if duplicated.any():
        raise RuntimeError(
            "duplicate facts:\n"
            + result.loc[
                duplicated, ["company_name", "year", "metric"]
            ].to_string(index=False)
        )

    expected_companies = {str(item["name"]) for item in companies}
    actual_companies = set(result["company_name"].astype(str))
    actual_years = set(result["year"].astype(int))

    print("\n[counts by company/year]")
    print(
        result.groupby(["company_name", "year"])
        .size()
        .unstack(fill_value=0)
        .to_string()
    )
    print("\n[counts by metric]")
    print(result["metric"].value_counts().sort_index().to_string())
    print(f"\nrows={len(result)} companies={len(actual_companies)} years={sorted(actual_years)}")

    if actual_companies != expected_companies:
        raise RuntimeError(
            "company cohort mismatch: "
            f"missing={sorted(expected_companies - actual_companies)}, "
            f"extra={sorted(actual_companies - expected_companies)}"
        )
    if actual_years != set(years):
        raise RuntimeError(
            f"year mismatch: expected={years}, actual={sorted(actual_years)}"
        )
    if len(result) != 261:
        Path("outputs").mkdir(exist_ok=True)
        result.to_csv("outputs/dart_financials_hf_mismatch.csv", index=False)
        Path("outputs/dart_financials_hf_manifest.json").write_text(
            json.dumps(collected, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        raise RuntimeError(
            "DartLab reconstruction did not reproduce the interim-report "
            f"261 Financial Facts: got {len(result)}"
        )

    output = Path("data/dart_financials.csv")
    output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(output, index=False)

    manifest = {
        "source": "OpenDART fnlttSinglAcntAll via DartLab public parquet mirror",
        "mirror": "eddmpython/dartlab-data",
        "license": "CC BY 4.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "requested_companies": [str(item["name"]) for item in companies],
        "requested_years": years,
        "rows": int(len(result)),
        "normalization": (
            "FinSKILL-KG normalize_dart_records; CFS preferred, OFS fallback"
        ),
        "collected": collected,
    }
    Path("data/dart_financials.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"saved: {output}", flush=True)


if __name__ == "__main__":
    main()
