#!/usr/bin/env python3
"""Đo tài nguyên một tác vụ đại diện: ghép 2 video 720x1280 -> Reels 1080x1920 crossfade 0,5s."""
import json, resource, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import studio_core as core

work = ROOT / "tests" / "work"
before = resource.getrusage(resource.RUSAGE_CHILDREN)
t0 = time.time()
out = core.merge_videos([work / "vid_a.mp4", work / "vid_b.mp4"],
                        work / "benchmark-merge.mp4", crossfade=0.5)[0]
wall = time.time() - t0
after = resource.getrusage(resource.RUSAGE_CHILDREN)
info = core.probe(out)
print(json.dumps({
    "task": "merge_videos crossfade 0.5s, 2 clip 720x1280 (4s+3s) -> 1080x1920",
    "wall_seconds": round(wall, 2),
    "child_cpu_seconds": round((after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime), 2),
    "child_max_rss_mb": round(after.ru_maxrss / 1024, 1),
    "output": {k: info.get(k) for k in ("duration", "width", "height", "fps", "bit_rate", "size")},
}, ensure_ascii=False, indent=1))
