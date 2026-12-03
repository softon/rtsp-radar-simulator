"""Shared track-loading and microsecond-synchronized replay clock for UDP and TCP radar emitters."""

import json
import time
from typing import Callable, List, Optional, Tuple

from simulator.models import RadarFrame, RadarTarget


def load_radar_frames(tracks_file: str) -> Tuple[List[RadarFrame], float]:
    """Loads precomputed tracks JSON into typed RadarFrame objects and returns (frames, fps)."""
    with open(tracks_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    raw_frames = data.get("frames", [])
    if not raw_frames:
        raise ValueError("No frames found in tracks file.")

    fps = float(data.get("fps", 25.0))
    radar_frames: List[RadarFrame] = []
    for rf in raw_frames:
        targets = [
            RadarTarget(
                id=t["id"],
                x=t["x"],
                y=t["y"],
                speed_kmh=t["speed_kmh"],
                lane=t["lane"],
                target_class=t.get("target_class", t.get("class", "vehicle")),
                class_id=t.get("class_id", 1),
                azimuth_deg=t.get("azimuth_deg", 0.0),
                confidence=t.get("confidence", 0.9),
                bbox=t.get("bbox", [0, 0, 0, 0]),
            )
            for t in rf.get("targets", [])
        ]
        radar_frames.append(
            RadarFrame(
                frame_id=rf["frame_id"],
                timestamp=rf["timestamp"],
                targets=targets,
            )
        )
    return radar_frames, fps


def run_timed_replay(
    radar_frames: List[RadarFrame],
    send_fn: Callable[[RadarFrame], int],
    is_running_fn: Callable[[], bool],
    loop: bool = True,
    rate_scale: float = 1.0,
    on_frame_sent: Optional[Callable[[RadarFrame, int], None]] = None,
) -> None:
    """Replays radar_frames in real-time sync with video timestamps."""
    loop_count = 0
    while is_running_fn():
        start_wall_time = time.perf_counter()

        for frame in radar_frames:
            if not is_running_fn():
                break

            target_time = frame.timestamp / max(0.05, rate_scale)
            elapsed = time.perf_counter() - start_wall_time
            sleep_needed = target_time - elapsed
            if sleep_needed > 0.001:
                time.sleep(sleep_needed)

            send_fn(frame)
            if on_frame_sent:
                on_frame_sent(frame, loop_count)

        loop_count += 1
        if not loop:
            break
