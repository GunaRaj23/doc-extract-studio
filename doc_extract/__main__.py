"""Extract or review an invoice with line-by-line evidence."""
import argparse
import http.client
import json
from pathlib import Path
import sys

from .core import decode, review
from .providers import MODEL, generate

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MAX_DOCUMENT_BYTES = 16_000
MAX_RESPONSE_BYTES = 256_000


def read_text(path, maximum):
    with path.open("rb") as handle:
        data = handle.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError(f"Input exceeds {maximum} bytes")
    return data.decode("utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="Replay bundled examples; no generation")
    demo.add_argument("example", choices=("clean", "review"), nargs="?", default="clean")
    verify = sub.add_parser("verify", help="Validate an existing extraction; no generation")
    verify.add_argument("document", type=Path)
    verify.add_argument("extraction", type=Path)
    live = sub.add_parser("extract", help=f"Generate using local Ollama ({MODEL})")
    live.add_argument("document", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "demo":
            args.document = EXAMPLES / (args.example + ".txt")
            args.extraction = EXAMPLES / (args.example + ".json")
        document = read_text(args.document, MAX_DOCUMENT_BYTES)
        if not document.strip():
            raise ValueError("Document is empty")
        if args.command == "extract":
            raw, backend = generate(document), f"ollama:{MODEL}"
        else:
            raw = read_text(args.extraction, MAX_RESPONSE_BYTES)
            backend = "fixture-replay (no generation)" if args.command == "demo" else "provided-json (no generation)"
        data = decode(raw)
        result = review(document, data)
    except (OSError, http.client.HTTPException, ValueError) as err:
        # Errors identify the class of failure, without printing entire source or generated documents.
        print(f"Extraction error: {err}", file=sys.stderr)
        return 1
    print(json.dumps({"schema_version": 1, "backend": backend, "extraction": data, "review": result},
                     ensure_ascii=True, indent=2))
    return 0 if result["status"] == "checks_passed" else 2


if __name__ == "__main__":
    sys.exit(main())
