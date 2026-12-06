import math
from collections import deque
from typing import Dict, List, Tuple


class GroundProjector:
    """
    Projects pixel coordinates of vehicles onto real-world ground coordinates (X, Y) in meters
    using pinhole camera perspective, estimates physical dimensions, calculates smoothed speed
    over a sliding temporal window, determines lane numbers, and computes azimuth angles.
    """

    def __init__(
        self,
        frame_width: int,
        frame_height: int,
        min_distance_m: float = 22.0,     # Longitudinal distance at bottom of frame (v = H)
        max_distance_m: float = 105.0,    # Longitudinal distance at top of frame (v = 0)
        road_width_m: float = 14.0,       # Apparent road width across frame at min_distance_m
        lane_count: int = 3,              # Number of lanes
        speed_smoothing_alpha: float = 0.25,
        window_seconds: float = 0.35,     # Sliding window for velocity to suppress 1-frame jitter
    ):
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.min_dist = max(1.0, float(min_distance_m))
        self.max_dist = max(self.min_dist + 5.0, float(max_distance_m))
        self.road_width = max(2.0, float(road_width_m))
        self.lane_count = max(1, int(lane_count))
        self.alpha = speed_smoothing_alpha
        self.window_seconds = window_seconds

        # Virtual horizon pixel row v0 derived from pinhole geometry:
        # Y(v) = min_dist * (H - v0) / (v - v0), with Y(H) = min_dist and Y(0) = max_dist
        self.v0 = -(self.min_dist * self.frame_height) / (self.max_dist - self.min_dist)

        # Track history: track_id -> dict(points=deque[(t, x, y)], smoothed_speed=float|None)
        self._history: Dict[int, Dict] = {}

    def pixel_to_ground(self, u: float, v: float) -> Tuple[float, float, float]:
        """
        Converts pixel coordinates (u, v) (bottom-center of bounding box)
        to ground coordinates (X, Y in meters) and azimuth angle in degrees.
        """
        v_clamped = max(0.0, min(float(self.frame_height), float(v)))
        y_m = (self.min_dist * (self.frame_height - self.v0)) / max(1.0, (v_clamped - self.v0))
        y_m = max(self.min_dist, min(self.max_dist, y_m))

        # Horizontal scale narrows proportionally to min_dist / y_m in pinhole projection
        pixel_road_width = self.frame_width * (self.min_dist / y_m)
        center_u = self.frame_width / 2.0
        norm_u = (u - center_u) / max(1.0, (pixel_road_width / 2.0))
        norm_u = max(-1.5, min(1.5, norm_u))

        x_m = norm_u * (self.road_width / 2.0)
        azimuth_deg = math.degrees(math.atan2(x_m, max(1.0, y_m)))
        return round(float(x_m), 2), round(float(y_m), 2), round(float(azimuth_deg), 1)

    def ground_to_pixel(self, x_m: float, y_m: float) -> Tuple[int, int]:
        """Exact mathematical inverse of pixel_to_ground()."""
        y_clamped = max(self.min_dist, min(self.max_dist, float(y_m)))
        v = self.v0 + (self.min_dist * (self.frame_height - self.v0)) / y_clamped

        pixel_road_width = self.frame_width * (self.min_dist / y_clamped)
        center_u = self.frame_width / 2.0
        norm_u = x_m / (self.road_width / 2.0)
        u = center_u + norm_u * (pixel_road_width / 2.0)

        return int(round(u)), int(round(v))

    def estimate_lane(self, x_m: float) -> int:
        """Determines lane index (1 to lane_count, left to right) based on lateral offset."""
        half_w = self.road_width / 2.0
        norm_pos = (x_m + half_w) / self.road_width
        lane_idx = int(norm_pos * self.lane_count) + 1
        return max(1, min(self.lane_count, lane_idx))

    def estimate_box_size_m(self, x1: float, y1: float, x2: float, y2: float) -> Tuple[float, float]:
        """
        Estimates a bounding box's approximate physical (width_m, height_m)
        using the pinhole perspective scale at its ground contact row y2.
        """
        _, y_m, _ = self.pixel_to_ground((x1 + x2) / 2.0, y2)
        pixel_road_width = self.frame_width * (self.min_dist / max(1.0, y_m))
        px_per_m = max(1.0, pixel_road_width / self.road_width)
        return abs(x2 - x1) / px_per_m, abs(y2 - y1) / px_per_m

    def update_track(
        self,
        track_id: int,
        timestamp: float,
        u: float,
        v: float,
        is_clipped_v: bool = False,
    ) -> Tuple[float, float, float, float, int]:
        """
        Updates tracking state and returns (x_m, y_m, speed_kmh, azimuth_deg, lane).
        Uses a sliding time window and coasts speed when the ground contact point
        is clipped at the top/bottom border of the frame.
        """
        x_m, y_m, azimuth_deg = self.pixel_to_ground(u, v)
        lane = self.estimate_lane(x_m)

        if track_id not in self._history:
            # Initialize new track with active traffic median (or 40 km/h fallback)
            active_speeds = [
                h["smoothed_speed"]
                for h in self._history.values()
                if h["smoothed_speed"] is not None
            ]
            baseline = (
                sorted(active_speeds)[len(active_speeds) // 2]
                if active_speeds
                else 40.0
            )
            pts = deque(maxlen=24)
            if not is_clipped_v:
                pts.append((timestamp, x_m, y_m))
            self._history[track_id] = {
                "points": pts,
                "smoothed_speed": None,
                "fallback_speed": baseline,
            }
            return x_m, y_m, round(float(baseline), 1), azimuth_deg, lane

        hist = self._history[track_id]
        pts: deque = hist["points"]

        # Do not update speed from artificially pinned edge coordinates
        if is_clipped_v:
            spd = hist["smoothed_speed"] if hist["smoothed_speed"] is not None else hist["fallback_speed"]
            return x_m, y_m, round(float(spd), 1), azimuth_deg, lane

        pts.append((timestamp, x_m, y_m))

        # Find reference point roughly `window_seconds` ago inside the deque
        ref_point = None
        for pt in pts:
            if (timestamp - pt[0]) >= self.window_seconds:
                ref_point = pt
            else:
                break
        if ref_point is None and len(pts) >= 2:
            ref_point = pts[0]

        if ref_point is not None:
            dt = timestamp - ref_point[0]
            if dt >= 0.08:
                dx = x_m - ref_point[1]
                dy = y_m - ref_point[2]
                raw_speed_kmh = (math.hypot(dx, dy) / dt) * 3.6
                raw_speed_kmh = max(0.0, min(140.0, raw_speed_kmh))

                prev = hist["smoothed_speed"]
                if prev is None:
                    smoothed = raw_speed_kmh
                else:
                    # Reject extreme single-step box jumps (> +/- 20 km/h) before EMA
                    clamped_raw = max(prev - 20.0, min(prev + 20.0, raw_speed_kmh))
                    smoothed = self.alpha * clamped_raw + (1.0 - self.alpha) * prev
                hist["smoothed_speed"] = smoothed
                return x_m, y_m, round(float(smoothed), 1), azimuth_deg, lane

        spd = hist["smoothed_speed"] if hist["smoothed_speed"] is not None else hist["fallback_speed"]
        return x_m, y_m, round(float(spd), 1), azimuth_deg, lane

    def has_measured_speed(self, track_id: int) -> bool:
        hist = self._history.get(track_id)
        return hist is not None and hist["smoothed_speed"] is not None

    def prune_old_tracks(self, active_track_ids: List[int]):
        """Remove tracks that are no longer active to keep memory small."""
        active_set = set(active_track_ids)
        stale_keys = [k for k in self._history if k not in active_set]
        for k in stale_keys:
            del self._history[k]
