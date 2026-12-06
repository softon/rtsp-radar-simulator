import math
from typing import Dict, Tuple, Optional, List
import numpy as np

class GroundProjector:
    """
    Projects pixel coordinates of vehicles onto real-world ground coordinates (X, Y) in meters,
    calculates instantaneous speed in km/h, determines lane numbers, and calculates azimuth angles.
    """

    def __init__(
        self,
        frame_width: int,
        frame_height: int,
        horizon_ratio: float = 0.35,     # Road vanishing point/horizon ~35% from top
        min_distance_m: float = 8.0,      # Distance at bottom of frame
        max_distance_m: float = 120.0,    # Distance near horizon
        road_width_m: float = 14.0,       # Total road width in meters
        lane_count: int = 3,              # Number of lanes
        speed_smoothing_alpha: float = 0.25 # EMA smoothing factor
    ):
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.horizon_y = frame_height * horizon_ratio
        self.min_dist = min_distance_m
        self.max_dist = max_distance_m
        self.road_width = road_width_m
        self.lane_count = lane_count
        self.alpha = speed_smoothing_alpha

        # Track history for velocity smoothing: track_id -> dict
        self._history: Dict[int, Dict] = {}

    def pixel_to_ground(self, u: float, v: float) -> Tuple[float, float, float]:
        """
        Converts pixel coordinates (u, v) (typically bottom-center of bounding box)
        to ground coordinates (X, Y in meters) and azimuth angle in degrees.
        
        Returns:
            x_m: lateral position in meters (-width/2 to +width/2)
            y_m: longitudinal distance in meters (ahead of radar)
            azimuth_deg: angle from radar center in degrees
        """
        # Clamp v below horizon to prevent division by zero or negative distance
        v_clamped = max(v, self.horizon_y + 10.0)
        
        # Perspective depth formula: distance is inversely proportional to (v - horizon)
        norm_v = (self.frame_height - v_clamped) / max(1.0, (self.frame_height - self.horizon_y))
        norm_v = max(0.0, min(1.0, norm_v))
        
        # Non-linear perspective scaling for longitudinal distance Y
        # y increases rapidly as v approaches horizon
        y_m = self.min_dist + (self.max_dist - self.min_dist) * (norm_v ** 2)

        # Road width in pixels narrows with perspective as we look further
        # Width factor at horizon is narrower than at the bottom
        perspective_width_ratio = 1.0 - 0.7 * norm_v
        pixel_road_width = self.frame_width * perspective_width_ratio

        # Lateral displacement X from camera center (u = frame_width / 2)
        center_u = self.frame_width / 2.0
        norm_u = (u - center_u) / (pixel_road_width / 2.0)
        norm_u = max(-1.2, min(1.2, norm_u)) # Allow slight edge overhang
        
        x_m = norm_u * (self.road_width / 2.0)

        # Azimuth angle in degrees: arctan(X / Y)
        azimuth_deg = math.degrees(math.atan2(x_m, max(1.0, y_m)))

        return round(float(x_m), 2), round(float(y_m), 2), round(float(azimuth_deg), 1)

    def ground_to_pixel(self, x_m: float, y_m: float) -> Tuple[int, int]:
        """
        Inverts ground coordinates (X, Y in meters) back to image pixel coordinates (u, v).
        Allows projecting radar targets onto camera frames during Sensor Fusion.
        """
        y_clamped = max(self.min_dist, min(self.max_dist, y_m))
        norm_v = math.sqrt(max(0.0, (y_clamped - self.min_dist) / max(1.0, self.max_dist - self.min_dist)))
        v = self.frame_height - norm_v * (self.frame_height - self.horizon_y)

        perspective_width_ratio = 1.0 - 0.7 * norm_v
        pixel_road_width = self.frame_width * perspective_width_ratio

        center_u = self.frame_width / 2.0
        norm_u = x_m / (self.road_width / 2.0)
        u = center_u + norm_u * (pixel_road_width / 2.0)

        return int(round(u)), int(round(v))

    def estimate_lane(self, x_m: float) -> int:
        """Determines lane index (1 to lane_count, left to right) based on lateral offset."""
        half_w = self.road_width / 2.0
        # Normalize lateral position from 0 (left edge) to 1 (right edge)
        norm_pos = (x_m + half_w) / self.road_width
        lane_idx = int(norm_pos * self.lane_count) + 1
        return max(1, min(self.lane_count, lane_idx))

    def estimate_box_size_m(self, x1: float, y1: float, x2: float, y2: float) -> Tuple[float, float]:
        """
        Estimates a bounding box's approximate physical (width_m, height_m)
        using the perspective road scale at its ground contact row y2.
        """
        v_clamped = max(float(y2), self.horizon_y + 10.0)
        norm_v = (self.frame_height - v_clamped) / max(1.0, (self.frame_height - self.horizon_y))
        norm_v = max(0.0, min(1.0, norm_v))
        pixel_road_width = self.frame_width * (1.0 - 0.7 * norm_v)
        px_per_m = max(1.0, pixel_road_width / max(1.0, self.road_width))
        return abs(x2 - x1) / px_per_m, abs(y2 - y1) / px_per_m

    def update_track(
        self,
        track_id: int,
        timestamp: float,
        u: float,
        v: float
    ) -> Tuple[float, float, float, float, int]:
        """
        Updates tracking state and returns (x_m, y_m, speed_kmh, azimuth_deg, lane).
        Smooths speed over time using EMA.
        """
        x_m, y_m, azimuth_deg = self.pixel_to_ground(u, v)
        lane = self.estimate_lane(x_m)

        if track_id not in self._history:
            # First observation of this track: initialize
            initial_speed = 50.0 # Initial baseline traffic speed in km/h
            self._history[track_id] = {
                "last_t": timestamp,
                "last_x": x_m,
                "last_y": y_m,
                "smoothed_speed": initial_speed
            }
            return x_m, y_m, initial_speed, azimuth_deg, lane

        hist = self._history[track_id]
        dt = timestamp - hist["last_t"]

        if dt > 0.03: # Avoid divide by zero on duplicate timestamps
            dx = x_m - hist["last_x"]
            dy = y_m - hist["last_y"]
            dist_moved = math.sqrt(dx * dx + dy * dy)
            raw_speed_kmh = (dist_moved / dt) * 3.6

            # Cap unrealistic speed spikes due to tracking bounding box jumps
            raw_speed_kmh = max(0.0, min(160.0, raw_speed_kmh))

            # Apply Exponential Moving Average (EMA)
            smoothed_speed = self.alpha * raw_speed_kmh + (1.0 - self.alpha) * hist["smoothed_speed"]
            
            hist["last_t"] = timestamp
            hist["last_x"] = x_m
            hist["last_y"] = y_m
            hist["smoothed_speed"] = smoothed_speed
        else:
            smoothed_speed = hist["smoothed_speed"]

        return x_m, y_m, round(float(smoothed_speed), 1), azimuth_deg, lane

    def prune_old_tracks(self, active_track_ids: List[int]):
        """Remove tracks that are no longer active to keep memory small."""
        active_set = set(active_track_ids)
        stale_keys = [k for k in self._history if k not in active_set]
        for k in stale_keys:
            del self._history[k]
