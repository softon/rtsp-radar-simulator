import json
from typing import Dict, Any
from simulator.protocols.base import BaseRadarProtocol
from simulator.models import RadarFrame

class TCM863JsonProtocol(BaseRadarProtocol):
    """
    JSON over UDP Protocol for TCM863 Radar simulation.
    Ideal for rapid development, testing, and debugging with standard CLI network tools.
    """

    def encode(self, frame: RadarFrame) -> bytes:
        payload = {
            "radar_model": "TCM863",
            "frame_id": frame.frame_id,
            "timestamp": round(frame.timestamp, 3),
            "target_count": len(frame.targets),
            "targets": [
                {
                    "id": t.id,
                    "x": t.x,
                    "y": t.y,
                    "speed_kmh": t.speed_kmh,
                    "azimuth_deg": t.azimuth_deg,
                    "lane": t.lane,
                    "class": t.target_class,
                    "confidence": round(t.confidence, 2),
                    "bbox": t.bbox
                }
                for t in frame.targets
            ]
        }
        return json.dumps(payload).encode("utf-8")

    def decode(self, payload: bytes) -> Dict[str, Any]:
        return json.loads(payload.decode("utf-8"))
