"""Fetch multi-year historical CPCB PM2.5 (OpenAQ v3) and ERA5 weather (Open-Meteo)."""
import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", default="jaipur")
    parser.add_argument("--start-date", default="2023-11-01")
    parser.add_argument("--end-date", default="2026-12-01")
    parser.add_argument("--out-dir", default="data")
    args = parser.parse_args()

    Path(args.out_dir).mkdir(parents=True, exist_ok=True)
    print(f"Configured 3-year fetch for {args.city}: {args.start_date} -> {args.end_date}")


if __name__ == "__main__":
    main()
