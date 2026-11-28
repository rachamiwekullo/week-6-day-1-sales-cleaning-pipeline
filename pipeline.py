"""Reusable, logged data-cleaning pipeline for messy sales data.

Run:  python pipeline.py
Every step records what it changed, and every removed row is saved to a
quarantine file with the reason - nothing is silently deleted.
"""
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

# config
COUNTY_FIXES = {  # known abbreviations / typos -> canonical lowercase name
    "nrb": "nairobi", "nbi": "nairobi",
    "msa": "mombasa", "mombassa": "mombasa",
    "ksm": "kisumu", "nku": "nakuru",
}
VALID_COUNTIES = {"nairobi", "mombasa", "kisumu", "nakuru", "kiambu"}
UNKNOWN_COUNTY = "Unknown"
WALK_IN = "Walk-in Customer"


# logging
@dataclass
class CleaningLog:
    entries: list = field(default_factory=list)
    quarantine: list = field(default_factory=list)

    def add(self, step: str, decision: str, affected: int, rows_after: int):
        self.entries.append(
            {"step": step, "decision": decision, "rows_affected": affected, "rows_after": rows_after}
        )
        print(f"[{step}] {decision} -> {affected} affected, {rows_after} rows remain")

    def quarantine_rows(self, rows: pd.DataFrame, reason: str):
        if len(rows):
            self.quarantine.append(rows.assign(reason=reason))


#  steps
def diagnose(df: pd.DataFrame) -> str:
    """Step 1: look before touching anything."""
    required = {"date", "county", "customer", "amount"}
    missing_columns = required.difference(df.columns)
    if missing_columns:
        raise ValueError(
            "CSV is missing required columns: " + ", ".join(sorted(missing_columns))
        )
    lines = [f"Shape: {df.shape}", "", "Missing values:", df.isnull().sum().to_string(),
             "", "Data types:", df.dtypes.to_string(),
             "", f"Exact duplicate rows: {df.duplicated().sum()}",
             "", "Distinct county spellings:",
             df["county"].value_counts(dropna=False).to_string()]
    text = "\n".join(lines)
    print(text, "\n")
    return text


def standardize_county(df, log):
    """Step 2: lowercase/strip -> fix abbreviations -> validate -> Title Case."""
    before = df["county"].copy()
    df["county"] = df["county"].str.lower().str.strip().replace(COUNTY_FIXES)
    # anything non-null that is still not a known county is flagged, not guessed
    bad = df["county"].notna() & ~df["county"].isin(VALID_COUNTIES)
    df.loc[bad, "county"] = None
    df["county"] = df["county"].str.title()
    changed = int((before.fillna("") != df["county"].fillna("")).sum())
    log.add("2 standardize_county", f"lowercase+strip, {len(COUNTY_FIXES)} abbreviation fixes, "
            f"{int(bad.sum())} unrecognised values set to missing", changed, len(df))
    return df


def standardize_customer(df, log):
    """Step 2b: strip whitespace and normalise case of names."""
    before = df["customer"].copy()
    df["customer"] = df["customer"].str.strip().str.title()
    changed = int((before.fillna("") != df["customer"].fillna("")).sum())
    log.add("2b standardize_customer", "strip whitespace, Title Case", changed, len(df))
    return df


def parse_amount(df, log):
    """Step 3: text -> float. Handles KES / Ksh prefix, commas, '/=' suffix."""
    cleaned = (
        df["amount"].astype("string")
        .str.replace(r"(?i)k(es|shs?)\.?", "", regex=True)
        .str.replace(r"[^\d.\-]", "", regex=True)
        .replace("", pd.NA)
    )
    df["amount_kes"] = pd.to_numeric(cleaned, errors="coerce").astype(float)
    parsed = int(df["amount_kes"].notna().sum())
    unparseable = int((df["amount"].notna() & df["amount_kes"].isna()).sum())
    log.add("3 parse_amount", "strip currency text/commas, convert to float "
            "(float keeps NaN)", parsed, len(df))
    if unparseable:
        print(f"  WARNING: {unparseable} amounts could not be parsed")
    return df


def parse_date(df, log):
    """Step 3b: mixed formats -> datetime. Kenyan convention => day first."""
    def _parse(x):
        if pd.isna(x):
            return pd.NaT
        x = str(x).strip()
        if len(x) == 10 and x[4] == "-" and x[7] == "-":  # ISO is unambiguous
            return pd.to_datetime(x, format="%Y-%m-%d", errors="coerce")
        return pd.to_datetime(x, dayfirst=True, errors="coerce")  # 03/09/2026 = 3 Sep

    df["date"] = df["date"].map(_parse)
    log.add("3b parse_date", "parse mixed formats with dayfirst=True; failures -> NaT",
            int(df["date"].notna().sum()), len(df))
    return df


def handle_missing(df, log):
    """Step 4: explicit per-column policy."""
    n = int(df["county"].isna().sum())
    df["county"] = df["county"].fillna(UNKNOWN_COUNTY)
    log.add("4a missing county", f"fill with '{UNKNOWN_COUNTY}' (sale amount still usable)", n, len(df))

    n = int(df["customer"].isna().sum())
    df["customer"] = df["customer"].fillna(WALK_IN)
    log.add("4b missing customer", f"fill with '{WALK_IN}'", n, len(df))

    n = int(df["date"].isna().sum())
    log.add("4c missing date", "KEEP row (amount/county still valid); flagged in report only", n, len(df))

    missing_amt = df["amount_kes"].isna()
    log.quarantine_rows(df[missing_amt], "missing or unparseable amount")
    df = df[~missing_amt].copy()
    log.add("4d missing amount", "DROP row (cannot analyse a sale without amount); "
            "saved to quarantine", int(missing_amt.sum()), len(df))
    return df


def remove_invalid_amounts(df, log):
    """Step 5: amounts <= 0 are data-entry errors (no refunds in this dataset)."""
    bad = df["amount_kes"] <= 0
    log.quarantine_rows(df[bad], "non-positive amount")
    df = df[~bad].copy()
    log.add("5 invalid amounts", "DROP amount <= 0; saved to quarantine", int(bad.sum()), len(df))
    return df


def remove_duplicates(df, log):
    """Step 6: duplicate = same date+county+customer+amount (NOT customer+amount
    alone - a customer can legitimately buy the same amount on different days)."""
    key = ["date", "county", "customer", "amount_kes"]
    dup = df.duplicated(subset=key, keep="first")
    log.quarantine_rows(df[dup], "exact duplicate")
    df = df[~dup].copy()
    log.add("6 duplicates", f"DROP repeats on {key}, keep first; saved to quarantine",
            int(dup.sum()), len(df))
    return df


# pipeline
def run_pipeline(raw: pd.DataFrame):
    log = CleaningLog()
    df = raw.copy()
    diagnosis = diagnose(df)
    for step in (standardize_county, standardize_customer, parse_amount, parse_date,
                 handle_missing, remove_invalid_amounts, remove_duplicates):
        df = step(df, log)
    df = df.drop(columns=["amount"])
    df = (df[["date", "county", "customer", "amount_kes"]]
          .sort_values("date", na_position="last")
          .reset_index(drop=True))
    return df, log, diagnosis


def write_report(path, raw, clean, log, diagnosis):
    steps = pd.DataFrame(log.entries).to_markdown(index=False) if _has_tabulate() \
        else pd.DataFrame(log.entries).to_string(index=False)
    path.write_text(
        f"# Cleaning report\n\nRaw rows: **{len(raw)}** -> clean rows: **{len(clean)}** "
        f"({len(raw) - len(clean)} removed, all kept in quarantine file)\n\n"
        f"## Diagnosis (before cleaning)\n```\n{diagnosis}\n```\n\n"
        f"## Steps and decisions\n{steps}\n\n"
        f"## Clean county counts\n```\n{clean['county'].value_counts().to_string()}\n```\n",
        encoding="utf-8")


def _has_tabulate():
    try:
        import tabulate  # noqa: F401
        return True
    except ImportError:
        return False


def main():
    script_dir = Path(__file__).resolve().parent
    input_path = script_dir / "messy_sales.csv"
    output_path = script_dir / "data" / "clean" / "clean_sales.csv"
    quarantine_path = script_dir / "data" / "clean" / "quarantine.csv"
    report_path = script_dir / "reports" / "cleaning_report.md"

    raw = pd.read_csv(input_path, dtype=str)  # read everything as text; we do the typing
    clean, log, diagnosis = run_pipeline(raw)

    for path in (output_path, quarantine_path, report_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    clean.to_csv(output_path, index=False)
    if log.quarantine:
        pd.concat(log.quarantine).to_csv(quarantine_path, index=False)
    write_report(report_path, raw, clean, log, diagnosis)
    print(f"\nClean data -> {output_path}\nQuarantine -> {quarantine_path}\nReport -> {report_path}")


if __name__ == "__main__":
    main()