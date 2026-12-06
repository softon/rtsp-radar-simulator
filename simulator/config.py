import os
from dataclasses import dataclass, field

@dataclass
class SimulatorConfig:
    # RTSP Configuration
    rtsp_host: str = "127.0.0.1"
    rtsp_port: int = 8554
    rtsp_path: str = "live"
    
    # Radar Configuration (TCM873 TCP Server defaults; UDP legacy also supported)
    radar_host: str = "127.0.0.1"
    radar_port: int = 50000
    radar_protocol: str = "tcm873"         # "tcm873" (TCP), "tcm863_binary" (UDP), or "tcm863_json" (UDP)
    radar_rate_hz: float = 20.0
    
    # YOLO & Tracking Configuration
    model_path: str = "models/yolo11s.pt"
    device: str = "cuda:0"                 # "cuda:0" or "cpu"
    conf_threshold: float = 0.35
    iou_threshold: float = 0.45
    imgsz: int = 1280                      # Higher resolution improves 4K small/far vehicle accuracy
    tracker: str = "bytetrack.yaml"
    vehicle_classes: list = field(default_factory=lambda: [2, 3, 5, 7]) # car, motorcycle, bus, truck
    
    # Road / Ground Plane Calibration (Pinhole defaults for elevated road gantry camera)
    road_min_dist_m: float = 22.0          # Distance at bottom of camera frame (meters)
    road_max_dist_m: float = 105.0         # Distance at top of camera frame (meters)
    road_width_m: float = 14.0             # Apparent road width at min_dist (meters)
    lane_count: int = 3                    # Number of lanes
    
    # Binary paths
    mediamtx_bin: str = "bin/mediamtx"
    mediamtx_config: str = "bin/mediamtx.yml"

    @property
    def rtsp_url(self) -> str:
        return f"rtsp://{self.rtsp_host}:{self.rtsp_port}/{self.rtsp_path}"
