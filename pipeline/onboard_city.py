"""Onboard a city by building its H3 hexagon grid and static spatial features."""
import argparse
import json
from pathlib import Path
import h3
import pandas as pd


def build_h3_grid(bbox, resolution: int = 8) -> pd.DataFrame:
    min_lon, min_lat, max_lon, max_lat = bbox
    outer_ring = [
        (min_lat, min_lon),
        (min_lat, max_lon),
        (max_lat, max_lon),
        (max_lat, min_lon),
    ]
    poly = h3.LatLngPoly(outer_ring)
    cells = sorted(h3.polygon_to_cells(poly, res=resolution))
    rows = []
    for cell in cells:
        lat, lon = h3.cell_to_latlng(cell)
        rows.append({
            "h3_id": cell,
            "lat": lat,
            "lon": lon,
            "road_length_m": 0.0,
            "industrial_area_m2": 0.0,
            "green_area_m2": 0.0,
            "urban_heat_proxy": 0.0,
        })
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", default="jaipur")
    parser.add_argument("--config", default="configs/cities.json")
    parser.add_argument("--out-dir", default="backend/artifacts")
    args = parser.parse_args()

    cfg = json.loads(Path(args.config).read_text())[args.city]
    grid_df = build_h3_grid(cfg["bbox"], resolution=cfg.get("h3_resolution", 8))
    out_path = Path(args.out_dir) / args.city
    out_path.mkdir(parents=True, exist_ok=True)
    grid_df.to_parquet(out_path / "hex_static.parquet", index=False)
    print(f"Saved {len(grid_df)} H3 cells for {cfg['name']} to {out_path / 'hex_static.parquet'}")


if __name__ == "__main__":
    main()
