"""Stage external DSR data into deploy_data/ for container builds.

Reads the source paths from app.config so the filenames are not duplicated.
A missing source file fails loudly because a half-staged image is worse than no image.
"""

import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config

DST_ROOT = os.path.join(config.ROOT, "deploy_data")


def _mb(n):
    return n / (1024 * 1024)


def _paths_to_stage():
    paths = [config.SRC_DB]
    for trade in config.PDFS.values():
        for path in trade.values():
            paths.append(path)
    return paths


def _rel_within_dsr_root(path):
    return os.path.relpath(path, config.DSR_ROOT)


def _stage_file(src):
    rel = _rel_within_dsr_root(src)
    dst = os.path.join(DST_ROOT, rel)
    src_size = os.path.getsize(src)

    if os.path.exists(dst) and os.path.getsize(dst) == src_size:
        print(f"  skipped (same size): {rel} ({_mb(src_size):.2f} MB)")
        return src_size

    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    print(f"  copied: {rel} ({_mb(src_size):.2f} MB)")
    return src_size


def main():
    paths = _paths_to_stage()
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        for p in missing:
            print(f"missing source: {p}")
        raise SystemExit(1)

    if os.path.isdir(DST_ROOT):
        for item in os.listdir(DST_ROOT):
            shutil.rmtree(os.path.join(DST_ROOT, item), ignore_errors=True)

    total = 0
    for src in paths:
        total += _stage_file(src)

    print(f"total staged: {len(paths)} files, {_mb(total):.2f} MB")


if __name__ == "__main__":
    main()
