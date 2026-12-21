"""Command-line entry point.

Usage:
    python -m mscbox scan <library-folder> [--manifest data/manifest.json]
    python -m mscbox stats  [--manifest data/manifest.json]
    python -m mscbox prepare [--segment 30] [--limit N]
    python -m mscbox tokenize
    python -m mscbox train --name <adapter> [--steps 500] [--lr 1e-4]
    python -m mscbox adapters
    python -m mscbox serve [--port 8765]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import paths
from .dataset import load_manifest, save_manifest, scan_library, summarise


def cmd_prepare(args: argparse.Namespace) -> int:
    from .prepare import prepare_library, clip_stats

    manifest = load_manifest(args.manifest)
    result = prepare_library(
        manifest["tracks"],
        out_root=str(paths.clips_dir()),
        segment_s=args.segment,
        limit=args.limit,
    )
    print(clip_stats(result))
    return 0


def cmd_tokenize(args: argparse.Namespace) -> int:
    from .training import tokenize_clips
    result = tokenize_clips(clips_index_path=Path(args.clips) / "clips.json",
                            base_model=getattr(args, "base_model", None))
    print(result)
    return 0


def cmd_train(args: argparse.Namespace) -> int:
    from .training import train_lora
    train_lora(
        name=args.name,
        steps=args.steps,
        lr=args.lr,
        rank=args.rank,
        batch_size=args.batch_size,
        clips_index_path=Path(args.clips) / "clips.json",
        base_model=args.base_model,
    )
    return 0


def cmd_adapters(args: argparse.Namespace) -> int:
    from .training import list_adapters
    adapters = list_adapters()
    if not adapters:
        print("No adapters yet — train one with `mscbox train --name <name>`")
        return 0
    for a in adapters:
        meta = a["metadata"] or {}
        print(f"- {a['name']} "
              f"(steps={meta.get('steps')}, rank={meta.get('rank')}, "
              f"clips={meta.get('dataset', {}).get('n_clips')}, "
              f"created={meta.get('created_at')})")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import webbrowser
    from .service import create_app

    app = create_app(manifest_path=args.manifest)
    url = f"http://{args.host}:{args.port}"
    print(f"mscbox UI: {url}")
    if not args.no_browser:
        webbrowser.open(url)
    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0

DEFAULT_MANIFEST = paths.manifest_path()


def cmd_scan(args: argparse.Namespace) -> int:
    from .dataset import merge_entries

    print(f"Scanning {args.folder} ...")
    entries = scan_library(args.folder)
    if not entries:
        print("No audio files found.", file=sys.stderr)
        return 1

    manifest_path = Path(args.manifest)
    # Merge with any existing manifest so captions/removals survive a rescan.
    if manifest_path.exists():
        old = load_manifest(manifest_path)["tracks"]
        entries, stats = merge_entries(old, entries,
                                       restore_removed=args.restore_removed)
        print(f"Merged: {stats['new_files']} new file(s), "
              f"{stats['kept_captions']} caption(s) kept")

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    save_manifest(manifest_path, args.folder, entries)

    print()
    print(summarise(entries))
    print(f"\nManifest written to: {manifest_path}")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    from .dataset import TrackEntry

    entries = [TrackEntry(**t) for t in manifest["tracks"]]
    print(f"Library root: {manifest['library_root']}")
    print(f"Generated at: {manifest['generated_at']}")
    print()
    print(summarise(entries))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mscbox", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Recursively scan a music folder and write the manifest")
    p_scan.add_argument("folder", help="Root folder of your music library")
    p_scan.add_argument("--manifest", default=str(DEFAULT_MANIFEST), help="Manifest output path")
    p_scan.add_argument("--restore-removed", action="store_true",
                        help="Bring previously removed tracks back into the library")
    p_scan.set_defaults(func=cmd_scan)

    p_stats = sub.add_parser("stats", help="Summarise the current manifest")
    p_stats.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_stats.set_defaults(func=cmd_stats)

    p_prep = sub.add_parser("prepare", help="Slice/normalize included tracks into training clips")
    p_prep.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_prep.add_argument("--segment", type=float, default=30.0, help="Segment length in seconds")
    p_prep.add_argument("--limit", type=int, default=None, help="Only prepare the first N tracks (testing)")
    p_prep.set_defaults(func=cmd_prepare)

    for name, fn in (("tokenize", cmd_tokenize), ("adapters", cmd_adapters)):
        p = sub.add_parser(name)
        p.add_argument("--clips", default=str(paths.clips_dir()))
        if name == "tokenize":
            p.add_argument("--base-model", default=None,
                           help="base model to tokenize for (stereo bases produce 8-codebook tokens)")
        p.set_defaults(func=fn)

    p_train = sub.add_parser("train", help="Fine-tune a LoRA adapter on prepared clips")
    p_train.add_argument("--name", required=True, help="Adapter name (saved under adapters/)")
    p_train.add_argument("--steps", type=int, default=500)
    p_train.add_argument("--lr", type=float, default=1e-4)
    p_train.add_argument("--rank", type=int, default=8)
    p_train.add_argument("--batch-size", type=int, default=4)
    p_train.add_argument("--base-model", default="facebook/musicgen-small",
                         help="base model to fine-tune (small/medium/large/stereo-large or a full HF id)")
    p_train.add_argument("--clips", default=str(paths.clips_dir()))
    p_train.set_defaults(func=cmd_train)

    p_serve = sub.add_parser("serve", help="Start the local web UI")
    p_serve.add_argument("--host", default="127.0.0.1",
                         help="bind address (use 0.0.0.0 inside containers)")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    p_serve.add_argument("--no-browser", action="store_true")
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())