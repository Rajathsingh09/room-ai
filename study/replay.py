"""Recalculate the December review from aggregate observations only."""
from datetime import date
import json
from pathlib import Path


def seconds_per_entry(row, mode):
    entries = row[f"{mode}_entries"]
    return row[f"{mode}_person_seconds"] / entries if entries else None


def main():
    rows = json.loads(Path(__file__).with_name("matched-days.json").read_text(encoding="utf-8"))
    changes = []
    for row in rows:
        silent = date.fromisoformat(row["silent_day"])
        voice = date.fromisoformat(row["voice_day"])
        if silent.weekday() != voice.weekday() or row["matched_seconds"] <= 0:
            raise ValueError(f"Check the match for {silent} and {voice}")
        a, b = (seconds_per_entry(row, mode) for mode in ("silent", "voice"))
        if a is not None and b is not None:
            changes.append(b - a)

    minutes = round(sum(r["matched_seconds"] for r in rows) / 60)
    print(f"{len(rows)} pairs | {minutes // 60}h {minutes % 60}m per condition")
    pooled = {}
    for mode in ("silent", "voice"):
        entries = sum(r[f"{mode}_entries"] for r in rows)
        if not entries:
            raise ValueError(f"No detected entries in {mode}")
        pooled[mode] = sum(r[f"{mode}_person_seconds"] for r in rows) / entries
        print(f"{mode:6} | {entries} entries | {pooled[mode] / 60:.2f} min/entry")
    delta = pooled["voice"] - pooled["silent"]
    print(f"Voice minus silent | {delta:+.2f} seconds/entry ({delta / pooled['silent']:+.1%})")
    print(f"Pairs | {sum(x > 0 for x in changes)} higher, {sum(x < 0 for x in changes)} lower, "
          f"{changes.count(0)} tied, {len(rows) - len(changes)} undefined")


if __name__ == "__main__":
    main()
