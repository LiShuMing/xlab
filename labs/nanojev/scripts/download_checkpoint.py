#!/usr/bin/env python3
"""Download NanoJev public Hugging Face checkpoint or dataset snapshot."""

from __future__ import annotations

import argparse
from pathlib import Path

from huggingface_hub import snapshot_download

MODEL_REPO = "C-Tianyu/NanoJev"
DATA_REPO = "C-Tianyu/NanoJev-Data"
DEFAULT_REVISION = "unified-games-v1"
MODEL_PATTERNS = [
    "best.safetensors",
    "config.json",
    "tokenizer/*",
    "backbone_config/*",
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-dir", required=True, help="Target local directory")
    parser.add_argument("--revision", default=DEFAULT_REVISION, help="Hugging Face release tag")
    parser.add_argument(
        "--dataset",
        action="store_true",
        help="Download C-Tianyu/NanoJev-Data instead of the model checkpoint",
    )
    args = parser.parse_args()

    target = Path(args.local_dir).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)

    if args.dataset:
        path = snapshot_download(
            repo_id=DATA_REPO,
            repo_type="dataset",
            revision=args.revision,
            local_dir=str(target),
        )
    else:
        path = snapshot_download(
            repo_id=MODEL_REPO,
            revision=args.revision,
            local_dir=str(target),
            allow_patterns=MODEL_PATTERNS,
        )
    print(f"Downloaded snapshot to: {path}")


if __name__ == "__main__":
    main()
