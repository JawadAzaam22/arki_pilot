from __future__ import annotations

import argparse
import json
from pathlib import Path

from .build import materialize, status
from .ingest import ingest_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="AgriPilot local-first, five-governorate Data Hub")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build", help="Build provenance-preserving local-first data layers")
    sub.add_parser("status", help="Show the latest Data Hub manifest")
    imp = sub.add_parser("import-csv", help="Normalize a CSV with an explicit field mapping")
    imp.add_argument("source_file")
    imp.add_argument("--mapping", required=True, help="JSON file: canonical field -> source CSV column")
    imp.add_argument("--dataset", required=True)
    imp.add_argument("--source", required=True)
    imp.add_argument("--source-url")
    imp.add_argument("--output", default="data/ingested")
    imp.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    if args.command == "build":
        result = materialize()
    elif args.command == "status":
        result = status()
    else:
        mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
        result = ingest_csv(args.source_file, args.output, dataset=args.dataset, source=args.source,
                            source_url=args.source_url, mapping=mapping, strict=args.strict)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
