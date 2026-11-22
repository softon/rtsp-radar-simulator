import struct
import time
from typing import Dict, Any, List
from simulator.protocols.base import BaseRadarProtocol
from simulator.models import RadarFrame, RadarTarget

class TCM863BinaryProtocol(BaseRadarProtocol):
    """
    Binary UDP protocol for Nanoradar TCM863 traffic radar with bounding box extension.
    
    Packet structure:
    - Magic Header: 0xAA 0x55 (2 bytes)
    - Version: 0x01 (1 byte)
    - Frame Counter: uint32 (4 bytes, Big-Endian)
    - Timestamp MS: uint32 (4 bytes, milliseconds since stream start)
    - Target Count: uint8 (1 byte, max 128)
    - Target Records (24 bytes each):
        - Target ID: uint16 (2 bytes)
        - Dist Y (longitudinal): int16 (scale: 0.1m, e.g. 450 = 45.0m)
        - Dist X (lateral): int16 (scale: 0.1m, signed, e.g. -35 = -3.5m)
        - Speed: int16 (scale: 0.1 km/h, signed, e.g. 620 = 62.0 km/h)
        - Azimuth: int16 (scale: 0.1 deg, signed, e.g. -25 = -2.5 deg)
        - Lane ID: uint8 (1 byte)
        - Class ID: uint8 (1=car, 2=truck, 3=bus, 4=motorcycle, 5=pedestrian)
        - Confidence: uint8 (0-100)
        - Reserved: uint8 (0)
        - BBox X1: uint16 (2 bytes)
        - BBox Y1: uint16 (2 bytes)
        - BBox X2: uint16 (2 bytes)
        - BBox Y2: uint16 (2 bytes)
        - Padding: 2 bytes (0x00 0x00)
    - Checksum: uint16 (Sum of all previous bytes % 65536)
    - Tail: 0x0D 0x0A (2 bytes)
    """

    MAGIC_HEADER = b"\xAA\x55"
    MAGIC_TAIL = b"\r\n"
    VERSION = 1
    TARGET_RECORD_SIZE = 24

    CLASS_MAP_REV = {
        "car": 1,
        "truck": 2,
        "bus": 3,
        "motorcycle": 4,
        "person": 5,
        "bicycle": 6,
    }
    CLASS_MAP = {v: k for k, v in CLASS_MAP_REV.items()}

    def encode(self, frame: RadarFrame) -> bytes:
        target_count = min(len(frame.targets), 128)
        ts_ms = int(frame.timestamp * 1000) & 0xFFFFFFFF

        header = struct.pack(
            ">2sBIIB",
            self.MAGIC_HEADER,
            self.VERSION,
            frame.frame_id & 0xFFFFFFFF,
            ts_ms,
            target_count
        )

        records = bytearray()
        for target in frame.targets[:target_count]:
            dist_y_int = int(round(target.y * 10))
            dist_x_int = int(round(target.x * 10))
            speed_int = int(round(target.speed_kmh * 10))
            azimuth_int = int(round(target.azimuth_deg * 10))
            cls_id = self.CLASS_MAP_REV.get(target.target_class.lower(), 1)
            conf_int = int(min(100, max(0, round(target.confidence * 100))))

            dist_y_int = max(-32768, min(32767, dist_y_int))
            dist_x_int = max(-32768, min(32767, dist_x_int))
            speed_int = max(-32768, min(32767, speed_int))
            azimuth_int = max(-32768, min(32767, azimuth_int))

            # Bounding box coordinates
            bx1, by1, bx2, by2 = target.bbox if (target.bbox and len(target.bbox) == 4) else [0, 0, 0, 0]
            bx1 = max(0, min(65535, int(bx1)))
            by1 = max(0, min(65535, int(by1)))
            bx2 = max(0, min(65535, int(bx2)))
            by2 = max(0, min(65535, int(by2)))

            rec = struct.pack(
                ">HhhhhBBBBHHHH2s",
                target.id & 0xFFFF,
                dist_y_int,
                dist_x_int,
                speed_int,
                azimuth_int,
                target.lane & 0xFF,
                cls_id & 0xFF,
                conf_int,
                0,                  # reserved
                bx1,
                by1,
                bx2,
                by2,
                b"\x00\x00"         # padding to 24 bytes
            )
            records.extend(rec)

        body = header + bytes(records)
        checksum = sum(body) & 0xFFFF
        tail = struct.pack(">H2s", checksum, self.MAGIC_TAIL)

        return body + tail

    def decode(self, payload: bytes) -> Dict[str, Any]:
        """Decodes raw binary packet back into dictionary."""
        if len(payload) < 16:
            raise ValueError(f"Packet too short ({len(payload)} bytes)")

        magic_header, version, frame_id, ts_ms, count = struct.unpack_from(">2sBIIB", payload, 0)
        if magic_header != self.MAGIC_HEADER:
            raise ValueError(f"Invalid magic header: {magic_header.hex()}")

        # Detect whether packet is standard 16-byte or extended 24-byte record
        rec_size = 24 if len(payload) == 12 + count * 24 + 4 else 16
        expected_len = 12 + count * rec_size + 4

        if len(payload) != expected_len:
            raise ValueError(f"Length mismatch: got {len(payload)}, expected {expected_len}")

        checksum, magic_tail = struct.unpack_from(">H2s", payload, 12 + count * rec_size)
        if magic_tail != self.MAGIC_TAIL:
            raise ValueError(f"Invalid magic tail: {magic_tail.hex()}")

        calc_checksum = sum(payload[:12 + count * rec_size]) & 0xFFFF
        if checksum != calc_checksum:
            raise ValueError(f"Checksum failed: expected {checksum}, got {calc_checksum}")

        targets = []
        offset = 12
        for _ in range(count):
            if rec_size == 24:
                target_id, dy, dx, speed, azimuth, lane, cls_id, conf, _, bx1, by1, bx2, by2, _ = struct.unpack_from(
                    ">HhhhhBBBBHHHH2s", payload, offset
                )
                bbox = [bx1, by1, bx2, by2]
            else:
                target_id, dy, dx, speed, azimuth, lane, cls_id, conf, _ = struct.unpack_from(
                    ">HhhhhBBB3s", payload, offset
                )
                bbox = []

            targets.append({
                "id": target_id,
                "x": dx / 10.0,
                "y": dy / 10.0,
                "speed_kmh": speed / 10.0,
                "azimuth_deg": azimuth / 10.0,
                "lane": lane,
                "class": self.CLASS_MAP.get(cls_id, "unknown"),
                "confidence": conf / 100.0,
                "bbox": bbox
            })
            offset += rec_size

        return {
            "radar_model": "TCM863_Binary",
            "frame_id": frame_id,
            "timestamp_ms": ts_ms,
            "target_count": count,
            "targets": targets
        }
