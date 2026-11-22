from dataclasses import dataclass, asdict
from typing import List, Optional

@dataclass
class RadarTarget:
    """Represents a single target detected/tracked by the simulated radar."""
    id: int
    x: float            # Lateral distance in meters (negative = left, positive = right)
    y: float            # Longitudinal distance in meters (distance ahead of radar)
    speed_kmh: float    # Current instantaneous speed in km/h
    lane: int           # Estimated lane (1, 2, 3...)
    target_class: str   # 'car', 'truck', 'bus', 'motorcycle', 'person'
    class_id: int       # Numeric classification ID
    azimuth_deg: float  # Azimuth angle from radar boresight in degrees
    confidence: float   # Confidence (0.0 to 1.0)
    bbox: List[int]     # [x1, y1, x2, y2] in pixels

    def to_dict(self):
        return asdict(self)

@dataclass
class RadarFrame:
    """Represents a single temporal cycle of the radar."""
    frame_id: int
    timestamp: float    # Time offset from video start in seconds
    targets: List[RadarTarget]

    def to_dict(self):
        return {
            "frame_id": self.frame_id,
            "timestamp": self.timestamp,
            "target_count": len(self.targets),
            "targets": [t.to_dict() for t in self.targets]
        }
