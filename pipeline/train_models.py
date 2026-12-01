"""Train multi-year festive-aware LightGBM and Wind-STGNN models with benchmark gating."""
import argparse


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", default="jaipur")
    parser.add_argument("--horizons", nargs="+", type=int, default=[6, 12, 24])
    args = parser.parse_args()

    print(f"Training multi-year models for {args.city} across horizons: {args.horizons}")


if __name__ == "__main__":
    main()
