"""
Nanoradar TCM873 Radar Communication Protocol (V1.0.3).

Implements:
1. Radar Information Transmission (Section 4.5, Tables 4-11 to 4-15, Big-Endian):
   - Header (0xA55A, Total Length)
   - Summary Information (0xA77A, 35 bytes)
   - Target Information (0xA88A, 5 + 40 * N1 bytes)
   - Traffic Information (0xA66A, 5 + 17 * N2 bytes)
   - Point Cloud Information (0xA99A, 5 + 10 * N3 bytes)
   - Outer Checksum (1 byte)
2. Control Command Frames (Sections 3.2, 4.1-4.8, Little-Endian ints / Big-Endian ASCII strings):
   - getVer, getPara, setPara, reboot, factory reset
"""

import math
import struct
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from simulator.models import RadarFrame, RadarTarget
from simulator.protocols.base import BaseRadarProtocol


class TCM873Protocol(BaseRadarProtocol):
    """Encoder/decoder and command responder for the Nanoradar TCM873 radar."""

    FRAME_START = b"\xA5\x5A"
    SUMMARY_START = 0xA77A
    TARGET_START = 0xA88A
    TRAFFIC_START = 0xA66A
    POINT_CLOUD_START = 0xA99A

    SUMMARY_SIZE = 35
    SINGLE_TARGET_SIZE = 40
    SINGLE_TRAFFIC_SIZE = 17
    SINGLE_POINT_CLOUD_SIZE = 10

    # TCM873 Table 4-13 Target type:
    # 0: Small vehicle; 1: Person; 2: Non-motor vehicle; 3: Medium vehicle; 4: Large vehicle
    CLASS_TO_TCM873 = {
        "car": 0,
        "person": 1,
        "bicycle": 2,
        "motorcycle": 2,
        "bus": 3,
        "truck": 4,
    }
    TCM873_TO_CLASS = {
        0: "car",
        1: "person",
        2: "motorcycle",
        3: "bus",
        4: "truck",
    }

    # Parameter types from Section 5.1:
    # 0: int32, 1: uint32, 2: uint32 hex, 3: float32, 4: char[16]
    PARAM_DEFS: Dict[int, Tuple[int, Any]] = {
        0x38: (3, 0.0),          # Angle_correct
        0x32: (3, 0.0),          # Horizonta_Offset
        0x44: (1, 0),            # Detect_mode (0: off, non-zero: point cloud enabled)
        0xBE: (0, 0),            # targetMode
        0xD6: (3, 0.0),          # Sensitivity_set
        0x48: (3, 30.0),         # Stop_line_distance
        0x126: (0, 0),           # Stop_targ_disappear_time
        0x196: (3, 600.0),       # Eventdet_v_up_limite
        0x19A: (3, 0.0),         # Eventdet_v_down_limite
        0x122: (0, 0),           # Car_rersolution
        0x11E: (1, 0),           # Car_type_detc_sensit
        0x305: (3, 6.0),         # Go_mid_car_len
        0x309: (3, 10.0),        # Go_big_car_len
        0x30D: (3, 5.0),         # Come_mid_car_len
        0x311: (3, 9.0),         # Come_big_car_len
        0x10: (1, 4),            # Road_Num (1~12)
        0x14: (1, 0x13),         # Road_Direct (0x11~0x13)
        0xC6: (4, "192.168.10.123"),  # IP address
        0xFA: (4, "255.255.255.0"),   # Subnet mask
        0x10A: (4, "192.168.10.1"),   # Gateway
        0x11A: (1, 0),           # Factory reset code
        0x12A: (1, 0xAA55AA55),  # Channelized_road_sw
        0x12E: (1, 4),           # Channelized_road_num
        0x132: (1, 0x13),        # Channelized_road_dir
        0x172: (1, 0),           # Normal_road_ext_isobelt_pos
        0x186: (3, 0.0),         # Normal_road_isobelt_width
    }

    def __init__(
        self,
        lane_count: int = 3,
        device_id: int = 123,
        channel_id: int = 0,
        firmware_version: str = "1.0.3",
        include_traffic_info: bool = True,
        include_point_cloud: bool = False,
    ):
        self.lane_count = max(1, min(12, int(lane_count)))
        self.device_id = max(0, min(254, int(device_id)))
        self.channel_id = max(0, min(255, int(channel_id)))
        self.firmware_version = firmware_version
        self.include_traffic_info = include_traffic_info
        self.include_point_cloud = include_point_cloud

        # Live parameter store initialized from defaults
        self.params: Dict[int, Any] = {code: val for code, (_, val) in self.PARAM_DEFS.items()}
        self.params[0x10] = self.lane_count
        self.params[0x44] = 1 if include_point_cloud else 0

        # Cumulative per-lane counts for traffic flow information
        self._seen_ids_per_lane: Dict[int, set] = {}
        self._lane_counts: Dict[int, Dict[str, int]] = {}

    @staticmethod
    def _checksum8(data: bytes) -> int:
        return sum(data) & 0xFF

    @staticmethod
    def _clamp_i16(val: int) -> int:
        return max(-32768, min(32767, val))

    @staticmethod
    def _clamp_u16(val: int) -> int:
        return max(0, min(65535, val))

    def _build_target_block(self, targets: List[RadarTarget]) -> bytes:
        n1 = min(len(targets), 255)
        total_len = 5 + self.SINGLE_TARGET_SIZE * n1
        buf = bytearray(struct.pack(">HH", self.TARGET_START, total_len))

        for tgt in targets[:n1]:
            tid = tgt.id & 0xFFFF
            tid_low = tid & 0xFF
            tid_high = (tid >> 8) & 0xFF

            dist_y = self._clamp_u16(int(round(max(0.0, tgt.y) * 10.0)))
            dist_x = self._clamp_i16(int(round(tgt.x * 10.0)))

            # TCM873 Table 4-13 uses m/s scaled by 10 (precision 0.1 m/s)
            speed_mps = tgt.speed_kmh / 3.6
            long_vel = self._clamp_i16(int(round(speed_mps * 10.0)))
            trans_vel = 0

            tcm_type = self.CLASS_TO_TCM873.get(tgt.target_class.lower(), 0)
            lane = max(1, min(12, int(tgt.lane)))
            # Coil status: 0x4A51 (In) if near stop-line/detection zone, else 0x5157 (Outside circle)
            stop_dist = float(self.params.get(0x48, 30.0))
            coil_status = 0x4A51 if tgt.y <= stop_dist else 0x5157

            # 40-byte target record (18B + 22B = 40B, Big-Endian)
            rec = struct.pack(
                ">BHhhBBHBBhhBBHHBdd",
                tid_low,      # Target ID [7:0] (1B)
                dist_y,       # Longitudinal distance (2B, u16, 0.1m)
                dist_x,       # Lateral distance (2B, i16, 0.1m)
                long_vel,     # Longitudinal speed (2B, i16, 0.1 m/s)
                tcm_type,     # Target type (1B)
                lane,         # Lane number (1B)
                coil_status,  # Status of in and out coil (2B)
                0,            # Reserved (1B)
                0,            # Reserved (1B)
                trans_vel,    # Transverse velocity (2B, i16, 0.1 m/s)
                0,            # Reserved (2B, i16)
                0,            # Reserved (1B)
                0,            # Reserved (1B)
                0,            # Reserved (2B, u16)
                0,            # Reserved (2B, u16)
                tid_high,     # Target ID [15:8] (1B)
                0.0,          # Reserved (8B double)
                0.0,          # Reserved (8B double)
            )
            buf.extend(rec)

        buf.append(self._checksum8(buf))
        return bytes(buf)

    def _build_traffic_block(self, targets: List[RadarTarget]) -> Tuple[bytes, int, int]:
        n2 = min(self.lane_count, 8) if self.include_traffic_info else 0
        total_len = 5 + self.SINGLE_TRAFFIC_SIZE * n2
        buf = bytearray(struct.pack(">HH", self.TRAFFIC_START, total_len))

        if n2 > 0:
            lane_targets: Dict[int, List[RadarTarget]] = {i: [] for i in range(1, n2 + 1)}
            for tgt in targets:
                ln = max(1, min(n2, int(tgt.lane)))
                lane_targets[ln].append(tgt)
                seen = self._seen_ids_per_lane.setdefault(ln, set())
                counts = self._lane_counts.setdefault(ln, {"big": 0, "mid": 0, "small": 0})
                if tgt.id not in seen:
                    seen.add(tgt.id)
                    cls_code = self.CLASS_TO_TCM873.get(tgt.target_class.lower(), 0)
                    if cls_code == 4:
                        counts["big"] += 1
                    elif cls_code == 3:
                        counts["mid"] += 1
                    else:
                        counts["small"] += 1

            for ln in range(1, n2 + 1):
                t_list = lane_targets[ln]
                counts = self._lane_counts.get(ln, {"big": 0, "mid": 0, "small": 0})
                avg_mps = (
                    sum(t.speed_kmh / 3.6 for t in t_list) / len(t_list)
                    if t_list
                    else 0.0
                )
                space_occ = min(100.0, len(t_list) * 12.5)
                time_occ = min(100.0, len(t_list) * 10.0)
                headway_m = 100.0 / len(t_list) if t_list else 0.0
                headway_s = headway_m / max(1.0, avg_mps) if t_list else 0.0

                rec = struct.pack(
                    ">BHHHHHhHH",
                    ln,
                    self._clamp_u16(counts["big"]),
                    self._clamp_u16(counts["mid"]),
                    self._clamp_u16(counts["small"]),
                    self._clamp_u16(int(round(time_occ * 10.0))),
                    self._clamp_u16(int(round(space_occ * 10.0))),
                    self._clamp_i16(int(round(avg_mps * 10.0))),
                    self._clamp_u16(int(round(headway_s * 10.0))),
                    self._clamp_u16(int(round(headway_m * 10.0))),
                )
                buf.extend(rec)

        buf.append(self._checksum8(buf))
        return bytes(buf), n2, 1 if n2 > 0 else 0

    def _build_point_cloud_block(self, targets: List[RadarTarget]) -> Tuple[bytes, int]:
        detect_mode = int(self.params.get(0x44, 0))
        enabled = self.include_point_cloud or (detect_mode != 0)
        n3 = min(len(targets), 255) if enabled else 0
        total_len = 5 + self.SINGLE_POINT_CLOUD_SIZE * n3
        buf = bytearray(struct.pack(">HH", self.POINT_CLOUD_START, total_len))

        if n3 > 0:
            for idx, tgt in enumerate(targets[:n3], start=1):
                polar_dist = math.sqrt(tgt.x ** 2 + tgt.y ** 2)
                angle_deg = tgt.azimuth_deg
                radial_mps = tgt.speed_kmh / 3.6
                intensity = max(10.0, min(99.0, tgt.confidence * 100.0))

                rec = struct.pack(
                    ">HHhhh",
                    idx & 0xFFFF,
                    self._clamp_u16(int(round(polar_dist * 10.0))),
                    self._clamp_i16(int(round(angle_deg * 100.0))),
                    self._clamp_i16(int(round(radial_mps * 10.0))),
                    self._clamp_i16(int(round(intensity * 10.0))),
                )
                buf.extend(rec)

        buf.append(self._checksum8(buf))
        return bytes(buf), n3

    def _build_summary_block(
        self,
        n1: int,
        has_traffic: int,
        n3: int,
        traffic_status: int = 0,
    ) -> bytes:
        now = datetime.now()
        hour = now.hour if now.hour > 0 else 24  # Table 4-12 specifies 1~24
        lanes = max(1, min(12, int(self.params.get(0x10, self.lane_count))))

        body = struct.pack(
            ">HHBBBBBBBHBBBHBBBBBHHBIH",
            self.SUMMARY_START,             # Start Code (2B)
            self.SUMMARY_SIZE,              # Length = 35 (2B)
            1,                              # Packet status: 1=available (1B)
            min(n1, 255),                   # Number of targets N1 (1B)
            self.SINGLE_TARGET_SIZE,        # Single target size = 40 (1B)
            lanes,                          # Number of lanes (1B)
            0,                              # Reserved (1B)
            has_traffic,                    # Traffic info flag: 1/0 (1B)
            self.SINGLE_TRAFFIC_SIZE,       # Traffic info size = 17 (1B)
            60,                             # Reporting interval: 60s (2B)
            traffic_status,                 # Traffic status (1B)
            0,                              # Reserved (1B)
            0,                              # Reserved (1B)
            now.year,                       # Year (2B)
            now.month,                      # Month (1B)
            now.day,                        # Day (1B)
            hour,                           # Time/Hour (1B)
            now.minute,                     # Minute (1B)
            now.second,                     # Seconds (1B)
            now.microsecond // 1000,        # Milliseconds (2B)
            self.device_id,                 # Device ID (2B)
            self.channel_id,                # Channel ID (1B)
            n3,                             # Number of point cloud (4B)
            self.SINGLE_POINT_CLOUD_SIZE,   # Individual point cloud size = 10 (2B)
        )
        return body + bytes([self._checksum8(body)])

    def encode(self, frame: RadarFrame) -> bytes:
        """Encodes RadarFrame into an official TCM873 Table 4-11 big-endian binary packet."""
        targets = frame.targets[:255]
        target_block = self._build_target_block(targets)
        traffic_block, _, has_traffic = self._build_traffic_block(targets)
        point_cloud_block, n3 = self._build_point_cloud_block(targets)

        traffic_status = 1 if len(targets) >= 12 else 0
        summary_block = self._build_summary_block(
            n1=len(targets),
            has_traffic=has_traffic,
            n3=n3,
            traffic_status=traffic_status,
        )

        body = summary_block + target_block + traffic_block + point_cloud_block
        header = struct.pack(">2sH", self.FRAME_START, len(body))
        outer_checksum = bytes([self._checksum8(body)])
        return header + body + outer_checksum

    def decode(self, payload: bytes) -> Dict[str, Any]:
        """Decodes a TCM873 Table 4-11 Radar Information Transmission packet."""
        if len(payload) < 5 + self.SUMMARY_SIZE:
            raise ValueError(f"TCM873 packet too short ({len(payload)} bytes)")

        start_code, total_len = struct.unpack_from(">2sH", payload, 0)
        if start_code != self.FRAME_START:
            raise ValueError(f"Invalid start code: {start_code.hex()}")

        expected_total = 4 + total_len + 1
        if len(payload) != expected_total:
            raise ValueError(f"Length mismatch: got {len(payload)}, expected {expected_total}")

        body = payload[4 : 4 + total_len]
        outer_chk = payload[4 + total_len]
        if outer_chk != self._checksum8(body):
            raise ValueError(
                f"Outer checksum mismatch: expected {self._checksum8(body)}, got {outer_chk}"
            )

        # Parse Summary Information (35 bytes)
        (
            sum_start,
            sum_len,
            pkt_status,
            n1,
            single_tgt_size,
            lane_count,
            _,
            has_traffic,
            single_traffic_size,
            report_interval,
            traffic_status,
            _,
            _,
            year,
            month,
            day,
            hour,
            minute,
            second,
            ms,
            device_id,
            channel_id,
            n3,
            single_pc_size,
            sum_chk,
        ) = struct.unpack_from(">HHBBBBBBBHBBBHBBBBBHHBIHB", body, 0)

        if sum_start != self.SUMMARY_START:
            raise ValueError(f"Invalid summary start code: {hex(sum_start)}")
        if sum_chk != self._checksum8(body[:34]):
            raise ValueError("Summary checksum mismatch")

        offset = sum_len

        # Parse Target Information (0xA88A)
        tgt_start, tgt_len = struct.unpack_from(">HH", body, offset)
        if tgt_start != self.TARGET_START:
            raise ValueError(f"Invalid target block start code: {hex(tgt_start)}")

        targets: List[Dict[str, Any]] = []
        rec_offset = offset + 4
        for _ in range(n1):
            (
                tid_low,
                dist_y,
                dist_x,
                long_vel,
                tcm_type,
                lane,
                coil_status,
                _,
                _,
                trans_vel,
                _,
                _,
                _,
                _,
                _,
                tid_high,
                _,
                _,
            ) = struct.unpack_from(">BHhhBBHBBhhBBHHBdd", body, rec_offset)

            tid = (tid_high << 8) | tid_low
            speed_mps = long_vel / 10.0
            speed_kmh = round(speed_mps * 3.6, 1)
            y_m = round(dist_y / 10.0, 1)
            x_m = round(dist_x / 10.0, 1)
            azimuth_deg = round(math.degrees(math.atan2(x_m, max(1.0, y_m))), 1)

            targets.append({
                "id": tid,
                "x": x_m,
                "y": y_m,
                "speed_mps": round(speed_mps, 1),
                "speed_kmh": speed_kmh,
                "transverse_mps": round(trans_vel / 10.0, 1),
                "azimuth_deg": azimuth_deg,
                "lane": lane,
                "class": self.TCM873_TO_CLASS.get(tcm_type, "car"),
                "target_type": tcm_type,
                "coil_status": coil_status,
                "bbox": [],
            })
            rec_offset += single_tgt_size

        offset += tgt_len

        # Parse Traffic Information (0xA66A)
        traffic_lanes: List[Dict[str, Any]] = []
        if offset + 4 <= len(body):
            tr_start, tr_len = struct.unpack_from(">HH", body, offset)
            if tr_start == self.TRAFFIC_START:
                n2 = max(0, (tr_len - 5) // max(1, single_traffic_size))
                tr_off = offset + 4
                for _ in range(n2):
                    ln, big_f, mid_f, small_f, t_occ, s_occ, avg_v, hw_s, hw_m = struct.unpack_from(
                        ">BHHHHHhHH", body, tr_off
                    )
                    traffic_lanes.append({
                        "lane": ln,
                        "large_flow": big_f,
                        "medium_flow": mid_f,
                        "small_flow": small_f,
                        "time_occupancy_pct": t_occ / 10.0,
                        "space_occupancy_pct": s_occ / 10.0,
                        "avg_speed_mps": avg_v / 10.0,
                        "headway_s": hw_s / 10.0,
                        "headway_m": hw_m / 10.0,
                    })
                    tr_off += single_traffic_size
                offset += tr_len

        # Parse Point Cloud Information (0xA99A)
        point_cloud: List[Dict[str, Any]] = []
        if offset + 4 <= len(body):
            pc_start, pc_len = struct.unpack_from(">HH", body, offset)
            if pc_start == self.POINT_CLOUD_START:
                pc_off = offset + 4
                for _ in range(n3):
                    pc_id, p_dist, p_ang, p_vel, p_int = struct.unpack_from(">HHhhh", body, pc_off)
                    point_cloud.append({
                        "id": pc_id,
                        "distance_m": p_dist / 10.0,
                        "angle_deg": p_ang / 100.0,
                        "radial_mps": p_vel / 10.0,
                        "intensity": p_int / 10.0,
                    })
                    pc_off += single_pc_size

        return {
            "radar_model": "TCM873",
            "frame_id": 0,
            "packet_status": pkt_status,
            "device_id": device_id,
            "channel_id": channel_id,
            "timestamp_str": f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}:{second:02d}.{ms:03d}",
            "target_count": len(targets),
            "targets": targets,
            "traffic_lanes": traffic_lanes,
            "point_cloud": point_cloud,
        }

    # --- Control Command Protocol (Sections 3.2 & 4.1-4.8) ---

    @staticmethod
    def _build_command_reply(func_name: str, result: int, param_bytes: bytes = b"") -> bytes:
        func_bytes = func_name.encode("ascii")[:10].ljust(10, b"\x00")
        header = struct.pack(
            "<2s10siII",
            b"\xA5\x5A",
            func_bytes,
            result,
            1,  # Transmission direction: 1 = radar -> client
            len(param_bytes),
        )
        # Note: Start code bytes 0~1 are 0xA5 0x5A regardless of endianness
        return header + param_bytes

    def handle_command(self, request_bytes: bytes) -> Optional[bytes]:
        """
        Parses an incoming Section 3.2 Universal Packet Format command from a TCP client
        and returns the formatted TCM873 reply bytes.
        """
        if len(request_bytes) < 24 or request_bytes[:2] != self.FRAME_START:
            return None

        # Ensure it's not a Radar Information packet (bytes 4..5 == 0xA77A)
        if request_bytes[4:6] == b"\xA7\x7A":
            return None

        func_raw, _, direction, param_len = struct.unpack_from("<10siII", request_bytes, 2)
        if direction != 0:
            return None

        func_name = func_raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
        param_data = request_bytes[24 : 24 + param_len]

        if func_name == "getVer":
            ver_bytes = self.firmware_version.encode("ascii") + b"\x00"
            return self._build_command_reply("getVer", 0, ver_bytes)

        if func_name == "reboot":
            return self._build_command_reply("reboot", 0, b"")

        if func_name == "getPara":
            if len(param_data) < 4:
                return self._build_command_reply("getPara", -2, b"")
            cmd_code = struct.unpack_from("<I", param_data, 0)[0]
            if cmd_code not in self.PARAM_DEFS:
                return self._build_command_reply("getPara", -1, b"")

            ptype, _ = self.PARAM_DEFS[cmd_code]
            val = self.params.get(cmd_code, self.PARAM_DEFS[cmd_code][1])
            if ptype == 4:
                raw_str = str(val).encode("ascii")[:16].ljust(16, b"\x00")
                reply_params = struct.pack("<II", cmd_code, 16) + raw_str
            elif ptype == 3:
                reply_params = struct.pack("<IIf", cmd_code, 4, float(val))
            elif ptype == 0:
                reply_params = struct.pack("<IIi", cmd_code, 4, int(val))
            else:
                reply_params = struct.pack("<III", cmd_code, 4, int(val) & 0xFFFFFFFF)
            return self._build_command_reply("getPara", 0, reply_params)

        if func_name == "setPara":
            if len(param_data) < 8:
                return self._build_command_reply("setPara", -2, b"")
            cmd_code, val_len = struct.unpack_from("<II", param_data, 0)
            val_bytes = param_data[8 : 8 + val_len]

            if cmd_code == 0x11A:  # Restore factory settings (Table 4-3)
                if len(val_bytes) >= 4 and struct.unpack_from("<I", val_bytes, 0)[0] == 0x55AA:
                    self.params = {code: val for code, (_, val) in self.PARAM_DEFS.items()}
                    return self._build_command_reply("setPara", 0, b"")
                return self._build_command_reply("setPara", -2, b"")

            if cmd_code not in self.PARAM_DEFS:
                return self._build_command_reply("setPara", -1, b"")

            ptype, _ = self.PARAM_DEFS[cmd_code]
            if ptype == 4:
                self.params[cmd_code] = val_bytes.split(b"\x00", 1)[0].decode("ascii", errors="ignore")
            elif ptype == 3 and len(val_bytes) >= 4:
                self.params[cmd_code] = struct.unpack_from("<f", val_bytes, 0)[0]
            elif ptype == 0 and len(val_bytes) >= 4:
                self.params[cmd_code] = struct.unpack_from("<i", val_bytes, 0)[0]
            elif len(val_bytes) >= 4:
                self.params[cmd_code] = struct.unpack_from("<I", val_bytes, 0)[0]
            else:
                return self._build_command_reply("setPara", -2, b"")

            if cmd_code == 0x10:
                self.lane_count = max(1, min(12, int(self.params[0x10])))
            return self._build_command_reply("setPara", 0, b"")

        return None
