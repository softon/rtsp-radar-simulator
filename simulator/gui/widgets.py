"""Custom PySide6 widgets for video fusion preview and 2D radar scope."""

import math
from typing import Any, List, Optional, Sequence, Tuple, Union

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from simulator.models import RadarTarget


def speed_to_qcolor(speed_kmh: float) -> QColor:
    """Return a consistent status color for a given vehicle speed."""
    if speed_kmh > 80.0:
        return QColor(239, 68, 68)     # Red: speeding
    if speed_kmh > 60.0:
        return QColor(245, 158, 11)    # Amber: moderate
    if speed_kmh > 30.0:
        return QColor(34, 197, 94)     # Green: normal flow
    return QColor(56, 189, 248)        # Sky blue: slow / queuing


def speed_to_bgr(speed_kmh: float) -> Tuple[int, int, int]:
    """Return BGR tuple matching speed_to_qcolor for OpenCV drawing."""
    c = speed_to_qcolor(speed_kmh)
    return (c.blue(), c.green(), c.red())


def _extract_target_fields(target: Union[RadarTarget, dict]) -> dict:
    """Normalize RadarTarget dataclass or decoded dict into a uniform dict."""
    if isinstance(target, RadarTarget):
        return {
            "id": target.id,
            "x": target.x,
            "y": target.y,
            "speed_kmh": target.speed_kmh,
            "lane": target.lane,
            "class": target.target_class,
            "azimuth_deg": target.azimuth_deg,
            "bbox": target.bbox,
        }
    return {
        "id": target.get("id", 0),
        "x": float(target.get("x", 0.0)),
        "y": float(target.get("y", 0.0)),
        "speed_kmh": float(target.get("speed_kmh", 0.0)),
        "lane": target.get("lane", "-"),
        "class": target.get("class", target.get("target_class", "vehicle")),
        "azimuth_deg": float(target.get("azimuth_deg", 0.0)),
        "bbox": target.get("bbox", []),
    }


def render_annotated_frame(
    frame_bgr: np.ndarray,
    targets: Sequence[Union[RadarTarget, dict]],
    draw_boxes: bool = True,
    target_width: int = 1280,
) -> QImage:
    """
    Downscales frame_bgr for fast UI rendering, optionally draws radar bounding boxes
    and speed badges, and returns a standalone QImage (RGB888).
    """
    orig_h, orig_w = frame_bgr.shape[:2]
    scale = min(1.0, target_width / max(1, orig_w))
    disp_w = max(1, int(orig_w * scale))
    disp_h = max(1, int(orig_h * scale))

    if scale < 1.0:
        canvas = cv2.resize(frame_bgr, (disp_w, disp_h), interpolation=cv2.INTER_AREA)
    else:
        canvas = frame_bgr.copy()

    if draw_boxes and targets:
        for raw_tgt in targets:
            tgt = _extract_target_fields(raw_tgt)
            bbox = tgt["bbox"]
            if not bbox or len(bbox) != 4:
                continue
            x1 = max(0, int(bbox[0] * scale))
            y1 = max(0, int(bbox[1] * scale))
            x2 = min(disp_w - 1, int(bbox[2] * scale))
            y2 = min(disp_h - 1, int(bbox[3] * scale))
            if x2 <= x1 or y2 <= y1:
                continue

            speed = tgt["speed_kmh"]
            color = speed_to_bgr(speed)

            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)

            corner = min(14, max(4, (x2 - x1) // 4))
            cv2.line(canvas, (x1, y1), (x1 + corner, y1), (255, 255, 255), 2)
            cv2.line(canvas, (x1, y1), (x1, y1 + corner), (255, 255, 255), 2)
            cv2.line(canvas, (x2, y1), (x2 - corner, y1), (255, 255, 255), 2)
            cv2.line(canvas, (x2, y1), (x2, y1 + corner), (255, 255, 255), 2)

            foot_x = (x1 + x2) // 2
            cv2.circle(canvas, (foot_x, y2), 4, color, -1)
            cv2.circle(canvas, (foot_x, y2), 5, (255, 255, 255), 1)

            label = (
                f"#{tgt['id']} {str(tgt['class']).upper()} | "
                f"{speed:.1f} km/h | {tgt['y']:.1f}m | L{tgt['lane']}"
            )
            font_scale = 0.48
            thickness = 1
            (lw, lh), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
            by1 = max(0, y1 - lh - 8)
            cv2.rectangle(canvas, (x1, by1), (min(disp_w - 1, x1 + lw + 10), y1), color, -1)
            cv2.putText(
                canvas,
                label,
                (x1 + 5, max(lh + 2, y1 - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                (255, 255, 255),
                thickness,
                cv2.LINE_AA,
            )

    rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
    return qimg.copy()


class VideoPreviewWidget(QWidget):
    """Aspect-ratio preserving video display widget using direct QPainter rendering."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pixmap: Optional[QPixmap] = None
        self._placeholder_text: str = "Select a video and click Start Simulation to begin"
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def show_placeholder(self, message: str):
        self._pixmap = None
        self._placeholder_text = message
        self.update()

    def set_frame(self, qimage: QImage):
        self._pixmap = QPixmap.fromImage(qimage)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w, h = self.width(), self.height()
        painter.fillRect(0, 0, w, h, QColor(11, 17, 32))
        painter.setPen(QPen(QColor(30, 41, 59), 1))
        painter.drawRoundedRect(0, 0, w - 1, h - 1, 8, 8)

        if self._pixmap is not None and not self._pixmap.isNull():
            pw, ph = self._pixmap.width(), self._pixmap.height()
            scale = min((w - 4) / max(1, pw), (h - 4) / max(1, ph))
            dw = int(pw * scale)
            dh = int(ph * scale)
            dx = (w - dw) // 2
            dy = (h - dh) // 2
            painter.drawPixmap(dx, dy, dw, dh, self._pixmap)
        else:
            painter.setPen(QColor(100, 116, 139))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder_text)


class RadarScopeWidget(QWidget):
    """
    Top-down 2D Cartesian Radar Scope visualizing TCM863 FOV, lanes,
    range arcs, and live moving target blips.
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._targets: List[dict] = []
        self._max_range_m: float = 120.0
        self._road_width_m: float = 14.0
        self._lane_count: int = 3
        self.setMinimumSize(300, 360)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def set_geometry_params(self, max_range_m: float, road_width_m: float, lane_count: int):
        self._max_range_m = max(20.0, float(max_range_m))
        self._road_width_m = max(4.0, float(road_width_m))
        self._lane_count = max(1, int(lane_count))
        self.update()

    def set_targets(self, targets: Sequence[Union[RadarTarget, dict]]):
        self._targets = [_extract_target_fields(t) for t in targets]
        self.update()

    def clear_targets(self):
        self._targets = []
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()

        # Background
        painter.fillRect(0, 0, w, h, QColor(11, 17, 32))
        painter.setPen(QPen(QColor(30, 41, 59), 1))
        painter.drawRoundedRect(0, 0, w - 1, h - 1, 8, 8)

        margin_top = 28
        margin_bottom = 34
        margin_side = 24
        plot_h = max(40, h - margin_top - margin_bottom)
        plot_w = max(40, w - 2 * margin_side)

        origin_x = w / 2.0
        origin_y = h - margin_bottom

        # Lateral span shown on scope (wider than road width to show FOV)
        half_span_x = max(self._road_width_m * 0.9, 12.0)

        def to_px(x_m: float, y_m: float) -> QPointF:
            px = origin_x + (x_m / half_span_x) * (plot_w / 2.0)
            py = origin_y - (y_m / self._max_range_m) * plot_h
            return QPointF(px, py)

        # Draw 28-deg narrow beam cone (long-range TCM863 beam)
        cone_half_rad = math.radians(14.0)
        cone_x = self._max_range_m * math.tan(cone_half_rad)
        p0 = to_px(0.0, 0.0)
        p_left = to_px(-cone_x, self._max_range_m)
        p_right = to_px(cone_x, self._max_range_m)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(16, 185, 129, 22))
        painter.drawPolygon(QPolygonF([p0, p_left, p_right]))

        # Road surface band
        road_tl = to_px(-self._road_width_m / 2.0, self._max_range_m)
        road_br = to_px(self._road_width_m / 2.0, 0.0)
        painter.setBrush(QColor(30, 41, 59, 95))
        painter.drawRect(QRectF(road_tl, road_br))

        # Lane lines
        lane_w = self._road_width_m / self._lane_count
        for i in range(self._lane_count + 1):
            lx = -self._road_width_m / 2.0 + i * lane_w
            pt_bot = to_px(lx, 0.0)
            pt_top = to_px(lx, self._max_range_m)
            is_edge = i == 0 or i == self._lane_count
            pen = QPen(QColor(71, 85, 105) if is_edge else QColor(51, 65, 85), 1.5 if is_edge else 1.0)
            if not is_edge:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(pt_bot, pt_top)

        # Range grid lines (every 20m)
        step = 20 if self._max_range_m <= 140 else 40
        font_small = QFont("Sans", 8)
        painter.setFont(font_small)
        for r in range(step, int(self._max_range_m) + 1, step):
            y_px = to_px(0.0, float(r)).y()
            painter.setPen(QPen(QColor(30, 41, 59), 1))
            painter.drawLine(QPointF(margin_side, y_px), QPointF(w - margin_side, y_px))
            painter.setPen(QColor(100, 116, 139))
            painter.drawText(6, int(y_px + 4), f"{r}m")

        # Radar sensor icon at origin
        painter.setBrush(QColor(56, 189, 248))
        painter.setPen(QPen(QColor(255, 255, 255), 1.5))
        painter.drawEllipse(p0, 5, 5)
        painter.setPen(QColor(148, 163, 184))
        painter.drawText(int(origin_x - 36), h - 10, "TCM863 Radar")

        # Title
        painter.setFont(QFont("Sans", 9, QFont.Weight.Bold))
        painter.setPen(QColor(203, 213, 225))
        painter.drawText(12, 19, "2D RADAR SCOPE (TOP-DOWN)")

        # Draw target blips
        painter.setFont(QFont("Sans", 8, QFont.Weight.Bold))
        for tgt in self._targets:
            x_m = max(-half_span_x, min(half_span_x, tgt["x"]))
            y_m = max(0.0, min(self._max_range_m, tgt["y"]))
            pt = to_px(x_m, y_m)
            color = speed_to_qcolor(tgt["speed_kmh"])

            # Outer glow
            glow = QColor(color)
            glow.setAlpha(60)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(pt, 10, 10)

            # Blip
            painter.setBrush(color)
            painter.setPen(QPen(QColor(255, 255, 255), 1.5))
            painter.drawEllipse(pt, 5, 5)

            # Label
            painter.setPen(QColor(241, 245, 249))
            painter.drawText(int(pt.x() + 8), int(pt.y() + 3), f"#{tgt['id']} {tgt['speed_kmh']:.0f}km/h")
