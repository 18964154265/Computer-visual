#!/usr/bin/env python3
"""Audit the original UCI archive without third-party packages or data mutation."""
import argparse
import csv
import hashlib
import http.client
import io
import json
from pathlib import Path
import urllib.request
import urllib.error
import zipfile

SOURCE_URL = (
    "https://archive.ics.uci.edu/static/public/501/"
    "beijing%2Bmulti%2Bsite%2Bair%2Bquality%2Bdata.zip"
)
INNER_ARCHIVE = "PRSA2017_Data_20130301-20170228.zip"
FIELDS = ["PM2.5", "PM10", "SO2", "NO2", "CO", "O3", "TEMP", "PRES",
          "DEWP", "RAIN", "wd", "WSPM"]


def download(path):
    """Retry interrupted transfers, and publish only a complete, valid archive."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    for attempt in range(3):
        try:
            request = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "computer-visualization/0.1"})
            with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as target:
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    target.write(chunk)
            with zipfile.ZipFile(temporary) as archive:
                if archive.testzip() is not None or INNER_ARCHIVE not in archive.namelist():
                    raise zipfile.BadZipFile("Downloaded archive failed validation")
            temporary.replace(path)
            return
        except (OSError, http.client.HTTPException, urllib.error.URLError, zipfile.BadZipFile):
            temporary.unlink(missing_ok=True)
            if attempt == 2:
                raise


def audit(path):
    blob = path.read_bytes()
    stations = []
    missing = dict.fromkeys(FIELDS, 0)
    total = duplicates = 0
    with zipfile.ZipFile(io.BytesIO(blob)) as outer:
        if INNER_ARCHIVE not in outer.namelist():
            raise ValueError("Expected original 12-station archive is missing")
        with zipfile.ZipFile(io.BytesIO(outer.read(INNER_ARCHIVE))) as inner:
            files = sorted(n for n in inner.namelist() if n.endswith(".csv"))
            if len(files) != 12:
                raise ValueError(f"Expected 12 station CSVs, found {len(files)}")
            for name in files:
                seen = set()
                station_missing = dict.fromkeys(FIELDS, 0)
                station_names = set()
                count = station_duplicates = 0
                first = last = None
                with inner.open(name) as raw:
                    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                    required = set(FIELDS + ["year", "month", "day", "hour", "station"])
                    if not required.issubset(reader.fieldnames or []):
                        raise ValueError(f"Missing required fields in {name}")
                    for row in reader:
                        timestamp = "{:04d}-{:02d}-{:02d}T{:02d}:00:00".format(
                            *(int(row[k]) for k in ["year", "month", "day", "hour"]))
                        key = (row["station"], timestamp)
                        station_duplicates += key in seen
                        seen.add(key)
                        station_names.add(row["station"])
                        count += 1
                        first = timestamp if first is None else min(first, timestamp)
                        last = timestamp if last is None else max(last, timestamp)
                        for field in FIELDS:
                            station_missing[field] += row[field].strip() in ("", "NA")
                if len(station_names) != 1:
                    raise ValueError(f"Expected one station per CSV: {name}")
                stations.append({"station": next(iter(station_names)), "rows": count,
                                 "first_timestamp": first, "last_timestamp": last,
                                 "duplicate_station_hours": station_duplicates,
                                 "missing": station_missing})
                total += count
                duplicates += station_duplicates
                for field in FIELDS:
                    missing[field] += station_missing[field]
    return {
        "source_url": SOURCE_URL,
        "dataset_doi": "10.24432/C5RK5G",
        "archive_sha256": hashlib.sha256(blob).hexdigest(),
        "scope": "Original nested 12-station CSV archive; outer data.csv/test.csv excluded",
        "rows": total, "station_count": len(stations),
        "duplicate_station_hours": duplicates,
        "missing": {k: {"count": v, "fraction": v / total} for k, v in missing.items()},
        "stations": stations,
        "limitations": ["This audit does not establish sensor accuracy or causal relationships",
                        "Timestamp strings retain source clock values; timezone not certified by audit"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=Path("data/raw/beijing-air-quality.zip"))
    parser.add_argument("--output", type=Path, default=Path("docs/data-audit.json"))
    parser.add_argument("--download", action="store_true", help="Download only if archive is absent")
    args = parser.parse_args()
    if not args.archive.exists():
        if not args.download:
            parser.error("Archive absent; provide --archive or use --download")
        download(args.archive)
    result = audit(args.archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Audited {result['rows']} rows across {result['station_count']} stations -> {args.output}")


if __name__ == "__main__":
    main()
