"""
Example ANPR / Fusion Consumer
Demonstrates how an external ANPR application can ingest both the simulated RTSP video stream
and the synchronized Nanoradar TCM863 radar UDP packets, drawing real-time bounding boxes,
speed tags, and telemetry overlays directly on tracked vehicles.
"""

import cv2
import numpy as np
import socket
import threading
import time
from typing import List, Dict, Tuple
from simulator.protocols.tcm863_binary import TCM863BinaryProtocol
from simulator.projection import GroundProjector

RTSP_URL = "rtsp://127.0.0.1:8554/live"
RADAR_UDP_PORT = 9000

# Shared state
latest_radar_targets: List[Dict] = []
lock = threading.Lock()
running = True

def radar_udp_listener():
    """Background thread to receive and decode TCM863 UDP packets."""
    global latest_radar_targets, running
    proto = TCM863BinaryProtocol()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", RADAR_UDP_PORT))
    sock.settimeout(1.0)
    print(f"[Radar Thread] Listening on UDP port {RADAR_UDP_PORT}...")

    while running:
        try:
            data, _ = sock.recvfrom(4096)
            decoded = proto.decode(data)
            with lock:
                latest_radar_targets = decoded.get("targets", [])
        except socket.timeout:
            continue
        except Exception as e:
            if running:
                print(f"[Radar Error] {e}")

    sock.close()

def get_speed_color(speed_kmh: float) -> Tuple[int, int, int]:
    """Color-codes bounding box based on vehicle velocity."""
    if speed_kmh > 80.0:
        return (0, 0, 255)      # Red: High speed / Speeding
    elif speed_kmh > 60.0:
        return (0, 165, 255)    # Orange/Amber: Moderate speed
    elif speed_kmh > 30.0:
        return (0, 255, 0)      # Green: Normal traffic
    else:
        return (255, 200, 0)    # Cyan/Light Blue: Slow / Queuing

def draw_hud(frame: np.ndarray, targets: List[Dict]):
    """Draws semi-transparent HUD card in the top-left corner."""
    overlay = frame.copy()
    cv2.rectangle(overlay, (20, 20), (460, 150), (20, 20, 20), -1)
    cv2.addWeighted(overlay, 0.75, frame, 0.25, 0, frame)
    cv2.rectangle(frame, (20, 20), (460, 150), (0, 255, 200), 2)

    cv2.putText(frame, "ANPR SENSOR FUSION DEMO", (35, 55),
                cv2.FONT_HERSHEY_DUPLEX, 0.8, (255, 255, 255), 2)
    cv2.putText(frame, f"Radar Stream: TCM863 UDP :{RADAR_UDP_PORT} (ACTIVE)", (35, 85),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 200), 1)
    cv2.putText(frame, f"Active Tracked Vehicles: {len(targets)}", (35, 110),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1)
    cv2.putText(frame, "Speed Thresholds:  [<=60 km/h]  [60-80 km/h]  [>80 km/h]", (35, 135),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)

def main(rtsp_url: str = RTSP_URL, radar_port: int = RADAR_UDP_PORT):
    global running, RTSP_URL, RADAR_UDP_PORT
    RTSP_URL = rtsp_url
    RADAR_UDP_PORT = radar_port

    # 1. Start background radar UDP listener
    radar_thread = threading.Thread(target=radar_udp_listener, daemon=True)
    radar_thread.start()

    # 2. Connect to camera RTSP video feed
    print(f"[Camera] Connecting to {RTSP_URL}...")
    cap = cv2.VideoCapture(RTSP_URL)

    # Wait up to 5 seconds for connection
    start_t = time.time()
    while not cap.isOpened() and time.time() - start_t < 5.0:
        time.sleep(0.5)
        cap = cv2.VideoCapture(RTSP_URL)

    if not cap.isOpened():
        print(f"[Error] Failed to connect to RTSP stream at {RTSP_URL}")
        print("Ensure the simulator is running: python -m simulator.cli play")
        running = False
        return

    orig_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 4096
    orig_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 2160
    projector = GroundProjector(orig_w, orig_h)

    print("[Success] Connected to RTSP stream and Radar UDP port!")
    print("Press 'q' in the preview window or Ctrl+C to exit.")

    window_name = "ANPR Fusion: RTSP Camera + Radar TCM863 Bounding Boxes"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, 1280, 720)

    try:
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                time.sleep(0.01)
                continue

            with lock:
                targets = list(latest_radar_targets)

            # Draw bounding boxes and labels for each tracked radar target
            for tgt in targets:
                bbox = tgt.get("bbox")
                speed = float(tgt.get("speed_kmh", 0.0))
                dist_y = float(tgt.get("y", 0.0))
                dist_x = float(tgt.get("x", 0.0))
                lane = tgt.get("lane", "-")
                cls_name = str(tgt.get("class", "vehicle")).upper()
                target_id = tgt.get("id")

                # If bounding box is available, use it directly
                if bbox and len(bbox) == 4 and (bbox[2] > bbox[0]) and (bbox[3] > bbox[1]):
                    x1, y1, x2, y2 = [int(v) for v in bbox]
                else:
                    # Invert ground coordinates (X, Y) back to image pixels (Fusion mode)
                    px, py = projector.ground_to_pixel(dist_x, dist_y)
                    # Estimate bounding box width & height scaled by distance
                    box_h = max(30, int(2200.0 / max(5.0, dist_y)))
                    box_w = max(40, int(box_h * 1.2))
                    x1 = max(0, px - box_w // 2)
                    y1 = max(0, py - box_h)
                    x2 = min(orig_w, px + box_w // 2)
                    y2 = min(orig_h, py)

                color = get_speed_color(speed)

                # Draw main vehicle bounding box
                cv2.rectangle(frame, (x1, y1), (x2, y2), color, 4)

                # Draw corner brackets for high-tech HUD effect
                corner_len = min(25, (x2 - x1) // 4)
                cv2.line(frame, (x1, y1), (x1 + corner_len, y1), (255, 255, 255), 5)
                cv2.line(frame, (x1, y1), (x1, y1 + corner_len), (255, 255, 255), 5)
                cv2.line(frame, (x2, y1), (x2 - corner_len, y1), (255, 255, 255), 5)
                cv2.line(frame, (x2, y1), (x2, y1 + corner_len), (255, 255, 255), 5)

                # Ground contact anchor dot
                foot_x = (x1 + x2) // 2
                foot_y = y2
                cv2.circle(frame, (foot_x, foot_y), 6, color, -1)
                cv2.circle(frame, (foot_x, foot_y), 8, (255, 255, 255), 2)

                # Label badge with speed and distance
                label = f"#{target_id} {cls_name} | {speed:.1f} km/h | {dist_y:.1f}m | L{lane}"
                font_scale = 0.8
                thickness = 2
                (lbl_w, lbl_h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)

                badge_y1 = max(0, y1 - lbl_h - 14)
                badge_y2 = y1

                # Badge background
                cv2.rectangle(frame, (x1, badge_y1), (x1 + lbl_w + 16, badge_y2), color, -1)
                cv2.putText(
                    frame,
                    label,
                    (x1 + 8, y1 - 8),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    font_scale,
                    (255, 255, 255),
                    thickness,
                    cv2.LINE_AA
                )

            # Draw HUD card
            draw_hud(frame, targets)

            # Display resized preview window (scaled down from 4K for smooth rendering)
            preview = cv2.resize(frame, (1280, 720))
            cv2.imshow(window_name, preview)

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break

    except KeyboardInterrupt:
        pass
    finally:
        running = False
        cap.release()
        cv2.destroyAllWindows()
        print("Consumer exited cleanly.")

if __name__ == "__main__":
    main()
