from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests
import yaml
from bs4 import BeautifulSoup


DOWNLOAD_PAGES = [
    "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/list.do",
    "https://opendart.fss.or.kr/disclosureinfo/fnltt/dwld/main.do",
    "https://dart.fss.or.kr/dsext002/main.do",
    "http://dart.fss.or.kr/dsext002/main.do",
]
DOWNLOAD_PAGE = DOWNLOAD_PAGES[0]
TARGET_YEARS = {2023, 2024, 2025}

METRIC_ALIASES = {
    "revenue": ["매출액", "매출", "수익(매출액)", "영업수익", "revenue", "sales"],
    "operating_income": ["영업이익", "영업이익(손실)", "operating income", "operating profit"],
    "net_income": ["당기순이익", "당기순이익(손실)", "분기순이익", "net income"],
    "assets": ["자산총계", "총자산", "assets"],
    "liabilities": ["부채총계", "총부채", "liabilities"],
    "equity": ["자본총계", "자본", "equity"],
}

BS_METRICS = {"assets", "liabilities", "equity"}
IS_METRICS = {"revenue", "operating_income", "net_income"}


def normalize_text(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip().lower()


ALIASES = {
    metric: {normalize_text(alias) for alias in aliases}
    for metric, aliases in METRIC_ALIASES.items()
}


def metric_for(account_name: object, allowed: set[str]) -> str | None:
    text = normalize_text(account_name)
    for metric in allowed:
        if text in ALIASES[metric]:
            return metric
    return None


def normalize_ticker(value: object) -> str:
    digits = "".join(re.findall(r"\d", str(value or "")))
    return digits[-6:].zfill(6) if digits else ""


def download_urls() -> dict[tuple[int, str], str]:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) "
                "AppleWebKit/537.36 Chrome/131 Safari/537.36"
            )
        }
    )

    debug = []
    errors = []
    for page in DOWNLOAD_PAGES:
        try:
            response = session.get(page, timeout=(8, 20), allow_redirects=True)
            response.raise_for_status()
        except Exception as exc:
            errors.append({"page": page, "error": repr(exc)})
            continue

        soup = BeautifulSoup(response.text, "html.parser")
        urls: dict[tuple[int, str], str] = {}

        for row in soup.find_all("tr"):
            cells = row.find_all("td")
            if len(cells) < 5:
                continue

            row_text = row.get_text(" ", strip=True)
            year_match = re.search(r"20\\d{2}", row_text)
            if not year_match:
                continue
            year = int(year_match.group())
            if year not in TARGET_YEARS or "사업보고서" not in row_text:
                continue

            # Both the current OpenDART page and the legacy DART page place
            # BS/IS download anchors in the first two financial-statement cells.
            anchors = row.find_all("a")
            anchor_debug = []
            for anchor in anchors:
                href = anchor.get("href", "")
                onclick = anchor.get("onclick", "")
                quoted = re.findall(r"['\\\"]([^'\\\"]+)['\\\"]", onclick)
                anchor_debug.append(
                    {
                        "text": anchor.get_text(" ", strip=True),
                        "href": href,
                        "onclick": onclick,
                        "quoted": quoted,
                    }
                )

            # Prefer known table positions (year, generated date, report, BS, IS).
            for kind, index in (("BS", 3), ("IS", 4)):
                if index >= len(cells):
                    continue
                anchor = cells[index].find("a")
                if anchor is None:
                    continue
                onclick = anchor.get("onclick", "")
                href = anchor.get("href", "")
                quoted = re.findall(r"['\\\"]([^'\\\"]+)['\\\"]", onclick)
                candidates = [href, *quoted]
                url = next(
                    (
                        item
                        for item in candidates
                        if item
                        and (
                            item.startswith("http://")
                            or item.startswith("https://")
                            or ".zip" in item.lower()
                        )
                    ),
                    "",
                )
                if url and not url.startswith(("http://", "https://")):
                    url = urljoin(response.url, url)
                if url:
                    urls[(year, kind)] = url

            debug.append(
                {
                    "page": page,
                    "resolved_page": response.url,
                    "year": year,
                    "row_text": row_text,
                    "anchors": anchor_debug,
                    "parsed": {
                        f"{year}-BS": urls.get((year, "BS")),
                        f"{year}-IS": urls.get((year, "IS")),
                    },
                }
            )

        missing = [
            f"{year}-{kind}"
            for year in sorted(TARGET_YEARS)
            for kind in ("BS", "IS")
            if (year, kind) not in urls
        ]
        if not missing:
            Path("outputs").mkdir(exist_ok=True)
            Path("outputs/opendart_bulk_debug.json").write_text(
                json.dumps(
                    {"selected_page": page, "errors": errors, "rows": debug},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            global DOWNLOAD_PAGE
            DOWNLOAD_PAGE = response.url
            return urls

        errors.append(
            {
                "page": page,
                "resolved_page": response.url,
                "error": f"download URL parse incomplete: {missing}",
            }
        )

    Path("outputs").mkdir(exist_ok=True)
    Path("outputs/opendart_bulk_debug.json").write_text(
        json.dumps({"errors": errors, "rows": debug}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    raise RuntimeError(f"OpenDART/DART bulk page unavailable or unparseable: {errors}")


def decode_member_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    try:
        return name.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


def read_txt(raw: bytes) -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in ("cp949", "euc-kr", "utf-8-sig", "utf-8"):
        try:
            return pd.read_csv(io.BytesIO(raw), sep="\t", encoding=encoding, dtype=str)
        except Exception as exc:  # pragma: no cover - diagnostic fallback
            last_error = exc
    raise RuntimeError(f"cannot decode OpenDART TXT: {last_error}")


def current_value_column(frame: pd.DataFrame) -> str:
    if "당기" in frame.columns:
        return "당기"
    candidates = [col for col in frame.columns if str(col).startswith("당기")]
    if not candidates:
        raise RuntimeError(f"current-period column not found: {list(frame.columns)}")
    return candidates[0]


def amount(value: object) -> float | None:
    text = str(value or "").replace(",", "").strip()
    if not text or text in {"-", "nan", "None"}:
        return None
    text = text.replace("(", "-").replace(")", "")
    try:
        return float(text)
    except ValueError:
        return None


def extract_zip(
    session: requests.Session,
    url: str,
    year: int,
    kind: str,
    companies: list[dict],
) -> list[dict]:
    response = session.get(url, timeout=90)
    response.raise_for_status()

    try:
        archive = zipfile.ZipFile(io.BytesIO(response.content))
    except zipfile.BadZipFile as exc:
        preview = response.content[:500].decode("utf-8", errors="replace")
        raise RuntimeError(
            f"not a zip for {year}-{kind}: url={url} content={preview!r}"
        ) from exc

    target_by_ticker = {item["ticker"]: item for item in companies}
    allowed = BS_METRICS if kind == "BS" else IS_METRICS
    candidates: dict[tuple[str, str], list[tuple[int, dict]]] = {}

    member_debug = []
    for info in archive.infolist():
        name = decode_member_name(info)
        if not name.lower().endswith(".txt"):
            continue
        connected = "연결" in name
        raw = archive.read(info)
        frame = read_txt(raw)

        member_debug.append(
            {
                "year": year,
                "kind": kind,
                "name": name,
                "connected": connected,
                "columns": list(frame.columns),
                "rows": len(frame),
            }
        )

        ticker_col = next(
            (c for c in frame.columns if normalize_text(c) in {"종목코드", "주식코드"}),
            None,
        )
        company_col = next(
            (c for c in frame.columns if normalize_text(c) in {"회사명", "법인명"}),
            None,
        )
        account_col = next(
            (c for c in frame.columns if normalize_text(c) in {"항목명", "계정명"}),
            None,
        )
        if not ticker_col or not company_col or not account_col:
            continue

        value_col = current_value_column(frame)

        for row in frame.to_dict("records"):
            ticker = normalize_ticker(row.get(ticker_col))
            company = target_by_ticker.get(ticker)
            if company is None:
                continue
            metric = metric_for(row.get(account_col), allowed)
            if metric is None:
                continue
            value = amount(row.get(value_col))
            if value is None:
                continue

            key = (ticker, metric)
            item = {
                "company_code": ticker,
                "company_name": company["name"],
                "year": year,
                "metric": metric,
                "value": value,
                "unit": "KRW",
                "source_id": f"OPENDART-BULK-{year}-{ticker}",
                "source_name": "OpenDART annual report bulk download",
                "source_url": DOWNLOAD_PAGE,
                "fs_div": "CFS" if connected else "OFS",
            }
            priority = 0 if connected else 1
            candidates.setdefault(key, []).append((priority, item))

    Path("outputs/opendart_bulk_members.json").write_text(
        json.dumps(member_debug, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    rows = []
    for _, values in candidates.items():
        values.sort(key=lambda pair: pair[0])
        rows.append(values[0][1])
    return rows


def main() -> None:
    config = yaml.safe_load(
        Path("config/dart_companies.yaml").read_text(encoding="utf-8")
    )
    companies = [
        {"name": item["name"], "ticker": str(item["ticker"]).zfill(6)}
        for item in config["companies"]
    ]

    urls = download_urls()
    print("OpenDART bulk URLs:")
    for key, value in sorted(urls.items()):
        print(key, value)

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 FinSKILL-KG benchmark"})
    rows: list[dict] = []
    for year in sorted(TARGET_YEARS):
        for kind in ("BS", "IS"):
            part = extract_zip(session, urls[(year, kind)], year, kind, companies)
            print(f"{year} {kind}: {len(part)} normalized facts")
            rows.extend(part)

    frame = pd.DataFrame(rows)
    if frame.empty:
        raise RuntimeError("No financial facts were reconstructed.")

    frame = frame.drop_duplicates(["company_name", "year", "metric"], keep="first")
    frame = frame.sort_values(["company_name", "year", "metric"]).reset_index(drop=True)

    expected_companies = {item["name"] for item in companies}
    actual_companies = set(frame["company_name"])
    if actual_companies != expected_companies:
        raise RuntimeError(
            "company mismatch: "
            f"missing={sorted(expected_companies - actual_companies)}, "
            f"extra={sorted(actual_companies - expected_companies)}"
        )

    output = Path("data/dart_financials.csv")
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output, index=False)

    per_company = (
        frame.groupby(["company_name", "year"])["metric"]
        .apply(lambda values: sorted(values.tolist()))
        .reset_index()
        .to_dict("records")
    )
    manifest = {
        "source": "OpenDART bulk financial-information download",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "requested_companies": [item["name"] for item in companies],
        "requested_years": sorted(TARGET_YEARS),
        "rows": int(len(frame)),
        "collected": per_company,
        "note": (
            "Reconstructed without an API key from OpenDART's public bulk "
            "financial-information download. CFS is preferred and OFS is used "
            "only when a consolidated row is unavailable."
        ),
    }
    Path("data/dart_financials.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(frame.groupby(["year", "metric"]).size().unstack(fill_value=0))
    print(f"rows={len(frame)}")
    print(f"saved={output}")

    if len(frame) != 261:
        raise RuntimeError(
            "The reconstructed snapshot does not match the interim-report "
            f"261 Financial Facts (got {len(frame)}). Debug artifacts were saved."
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
