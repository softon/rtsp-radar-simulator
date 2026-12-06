"""Main PySide6 desktop GUI application for RTSP and Radar TCM863 Simulator."""

import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

import torch
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from simulator.config import SimulatorConfig
from simulator.resources import get_writable_data_dir, resolve_resource_path
from simulator.gui.widgets import (
    RadarScopeWidget,
    VideoPreviewWidget,
    _extract_target_fields,
    speed_to_qcolor,
)
from simulator.gui.workers import (
    AnalyzeWorker,
    PreviewWorker,
    SimulationWorker,
    read_tracks_summary,
)


DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Segoe UI", "Ubuntu", "Sans";
    font-size: 13px;
}
QGroupBox {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: bold;
    color: #94a3b8;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: #38bdf8;
    font-size: 12px;
    letter-spacing: 0.5px;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 5px;
    padding: 5px 8px;
    color: #f1f5f9;
    selection-background-color: #0284c7;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #38bdf8;
}
QPushButton {
    background-color: #334155;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 6px 12px;
    color: #f8fafc;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #475569;
}
QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}
QPushButton#primaryStart {
    background-color: #16a34a;
    border: 1px solid #22c55e;
    font-size: 14px;
    padding: 10px 16px;
}
QPushButton#primaryStart:hover {
    background-color: #15803d;
}
QPushButton#primaryStop {
    background-color: #dc2626;
    border: 1px solid #ef4444;
    font-size: 14px;
    padding: 10px 16px;
}
QPushButton#primaryStop:hover {
    background-color: #b91c1c;
}
QPushButton#analyzeBtn {
    background-color: #0284c7;
    border: 1px solid #38bdf8;
    padding: 7px 12px;
}
QPushButton#analyzeBtn:hover {
    background-color: #0369a1;
}
QProgressBar {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 5px;
    text-align: center;
    color: #f8fafc;
    height: 18px;
}
QProgressBar::chunk {
    background-color: #0284c7;
    border-radius: 4px;
}
QTabWidget::pane {
    border: 1px solid #334155;
    background-color: #1e293b;
    border-radius: 6px;
}
QTabBar::tab {
    background-color: #1e293b;
    border: 1px solid #334155;
    padding: 7px 16px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    color: #94a3b8;
}
QTabBar::tab:selected {
    background-color: #0f172a;
    color: #38bdf8;
    border-bottom-color: #0f172a;
    font-weight: bold;
}
QTableWidget {
    background-color: #0b1120;
    gridline-color: #1e293b;
    border: none;
    color: #e2e8f0;
}
QHeaderView::section {
    background-color: #1e293b;
    color: #94a3b8;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #334155;
    font-weight: bold;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
"""


class StatCard(QWidget):
    """Compact metric card for the top telemetry bar."""

    def __init__(self, title: str, initial: str = "—", accent: str = "#38bdf8", parent=None):
        super().__init__(parent)
        self.setStyleSheet(
            "background-color: #1e293b; border: 1px solid #334155; border-radius: 8px;"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(2)

        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("color: #94a3b8; font-size: 11px; border: none; font-weight: 600;")
        self.lbl_value = QLabel(initial)
        self.lbl_value.setStyleSheet(
            f"color: {accent}; font-size: 17px; font-weight: bold; border: none;"
        )
        layout.addWidget(lbl_title)
        layout.addWidget(self.lbl_value)

    def set_value(self, value: str, accent: Optional[str] = None):
        self.lbl_value.setText(value)
        if accent:
            self.lbl_value.setStyleSheet(
                f"color: {accent}; font-size: 17px; font-weight: bold; border: none;"
            )


class MainWindow(QMainWindow):
    """Desktop GUI for configuring, analyzing, and running the RTSP & Radar Simulator."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("RTSP & TCM863 Radar Simulator")
        self.resize(1380, 860)

        self._analyze_worker: Optional[AnalyzeWorker] = None
        self._sim_worker: Optional[SimulationWorker] = None
        self._preview_worker: Optional[PreviewWorker] = None
        self._tracks_meta: Optional[Dict] = None
        self._pending_start_after_analyze = False

        self._build_ui()
        self._refresh_tracks_status()
        self._update_endpoint_displays()
        self._sync_radar_scope_geometry()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        # Left scrollable sidebar
        sidebar_scroll = QScrollArea()
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setFixedWidth(380)
        sidebar_container = QWidget()
        sidebar_layout = QVBoxLayout(sidebar_container)
        sidebar_layout.setContentsMargins(0, 0, 6, 0)
        sidebar_layout.setSpacing(8)
        sidebar_scroll.setWidget(sidebar_container)

        sidebar_layout.addWidget(self._build_media_group())
        sidebar_layout.addWidget(self._build_rtsp_group())
        sidebar_layout.addWidget(self._build_radar_group())
        sidebar_layout.addWidget(self._build_calibration_group())

        # Primary Start/Stop button
        self.btn_toggle_sim = QPushButton("▶  Start Simulation")
        self.btn_toggle_sim.setObjectName("primaryStart")
        self.btn_toggle_sim.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_sim.clicked.connect(self._on_toggle_simulation)
        sidebar_layout.addWidget(self.btn_toggle_sim)
        sidebar_layout.addStretch(1)

        root_layout.addWidget(sidebar_scroll)

        # Right main workspace
        workspace = QVBoxLayout()
        workspace.setSpacing(10)

        # Top KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self.card_status = StatCard("STATUS", "IDLE", "#94a3b8")
        self.card_frame = StatCard("VIDEO FRAME", "0 / 0", "#38bdf8")
        self.card_packets = StatCard("PACKETS SENT", "0", "#a78bfa")
        self.card_targets = StatCard("ACTIVE TARGETS", "0", "#22c55e")
        self.card_clients = StatCard("TCP CLIENTS", "0", "#38bdf8")
        self.card_loop = StatCard("LOOP", "#1", "#f59e0b")
        for card in (
            self.card_status,
            self.card_frame,
            self.card_packets,
            self.card_targets,
            self.card_clients,
            self.card_loop,
        ):
            kpi_row.addWidget(card)
        workspace.addLayout(kpi_row)

        # Quick-copy stream endpoints bar
        endpoints_bar = QWidget()
        endpoints_bar.setStyleSheet(
            "background-color: #1e293b; border: 1px solid #334155; border-radius: 8px;"
        )
        ep_layout = QHBoxLayout(endpoints_bar)
        ep_layout.setContentsMargins(10, 6, 10, 6)
        ep_layout.setSpacing(8)

        lbl_rtsp_tag = QLabel("RTSP Link:")
        lbl_rtsp_tag.setStyleSheet("color: #94a3b8; font-weight: 600; border: none;")
        self.edit_top_rtsp = QLineEdit()
        self.edit_top_rtsp.setReadOnly(True)
        self.btn_top_copy_rtsp = QPushButton("Copy RTSP")
        self.btn_top_copy_rtsp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_top_copy_rtsp.clicked.connect(
            lambda: self._copy_endpoint(self.edit_top_rtsp.text(), self.btn_top_copy_rtsp, "Copy RTSP", "RTSP Link")
        )

        lbl_radar_tag = QLabel("Radar Address:")
        lbl_radar_tag.setStyleSheet("color: #94a3b8; font-weight: 600; border: none;")
        self.edit_top_radar = QLineEdit()
        self.edit_top_radar.setReadOnly(True)
        self.btn_top_copy_radar = QPushButton("Copy Radar")
        self.btn_top_copy_radar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_top_copy_radar.clicked.connect(
            lambda: self._copy_endpoint(self.edit_top_radar.text(), self.btn_top_copy_radar, "Copy Radar", "Radar Address")
        )

        ep_layout.addWidget(lbl_rtsp_tag)
        ep_layout.addWidget(self.edit_top_rtsp, 1)
        ep_layout.addWidget(self.btn_top_copy_rtsp)
        ep_layout.addSpacing(8)
        ep_layout.addWidget(lbl_radar_tag)
        ep_layout.addWidget(self.edit_top_radar, 1)
        ep_layout.addWidget(self.btn_top_copy_radar)
        workspace.addWidget(endpoints_bar)

        # Center vertical splitter (Video + Scope on top, Table + Logs on bottom)
        main_splitter = QSplitter(Qt.Orientation.Vertical)

        # Top visual area
        visual_widget = QWidget()
        visual_layout = QVBoxLayout(visual_widget)
        visual_layout.setContentsMargins(0, 0, 0, 0)
        visual_layout.setSpacing(6)

        # Preview toolbar
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("Preview Mode:"))
        self.combo_preview_mode = QComboBox()
        self.combo_preview_mode.addItem("Local Sync Overlay (Low CPU)", "local")
        self.combo_preview_mode.addItem("Live RTSP Client (End-to-End)", "rtsp")
        self.combo_preview_mode.addItem("Off (Headless Stream)", "off")
        self.combo_preview_mode.currentIndexChanged.connect(self._on_preview_mode_changed)
        toolbar.addWidget(self.combo_preview_mode)

        self.chk_draw_boxes = QCheckBox("Show Bounding Boxes & Speed Tags")
        self.chk_draw_boxes.setChecked(True)
        self.chk_draw_boxes.toggled.connect(self._on_draw_boxes_toggled)
        toolbar.addWidget(self.chk_draw_boxes)
        toolbar.addStretch(1)
        visual_layout.addLayout(toolbar)

        # Horizontal splitter: Video Preview + 2D Radar Scope
        viz_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.video_preview = VideoPreviewWidget()
        self.radar_scope = RadarScopeWidget()
        viz_splitter.addWidget(self.video_preview)
        viz_splitter.addWidget(self.radar_scope)
        viz_splitter.setStretchFactor(0, 3)
        viz_splitter.setStretchFactor(1, 1)
        visual_layout.addWidget(viz_splitter, 1)

        main_splitter.addWidget(visual_widget)

        # Bottom Tabs: Live Targets Table & Packet Log
        tabs = QTabWidget()

        self.targets_table = QTableWidget(0, 7)
        self.targets_table.setHorizontalHeaderLabels([
            "Target ID",
            "Class",
            "Dist Y (m)",
            "Lateral X (m)",
            "Speed (km/h)",
            "Lane",
            "Azimuth (°)",
        ])
        self.targets_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.targets_table.verticalHeader().setVisible(False)
        self.targets_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.targets_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tabs.addTab(self.targets_table, "Active Radar Targets")

        log_tab = QWidget()
        log_layout = QVBoxLayout(log_tab)
        log_layout.setContentsMargins(6, 6, 6, 6)
        self.lbl_last_packet = QLabel("Last Packet: —")
        self.lbl_last_packet.setStyleSheet("color: #38bdf8; font-family: monospace;")
        self.lbl_last_packet.setWordWrap(True)
        log_layout.addWidget(self.lbl_last_packet)

        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMaximumBlockCount(300)
        self.log_text.setFont(QFont("Monospace", 10))
        log_layout.addWidget(self.log_text)
        tabs.addTab(log_tab, "Packet Inspector & Logs")

        main_splitter.addWidget(tabs)
        main_splitter.setStretchFactor(0, 3)
        main_splitter.setStretchFactor(1, 2)

        workspace.addWidget(main_splitter, 1)
        root_layout.addLayout(workspace, 1)

    def _build_media_group(self) -> QGroupBox:
        box = QGroupBox("1. VIDEO & YOLO TRACKS")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        # Video input row
        layout.addWidget(QLabel("Input Video (MP4):"))
        vid_row = QHBoxLayout()
        resolved_vid = resolve_resource_path("sample.mp4")
        default_vid = str(resolved_vid) if resolved_vid.exists() else ""
        self.edit_video = QLineEdit(default_vid)
        btn_vid = QPushButton("Browse")
        btn_vid.clicked.connect(self._browse_video)
        vid_row.addWidget(self.edit_video, 1)
        vid_row.addWidget(btn_vid)
        layout.addLayout(vid_row)

        # Tracks cache row
        layout.addWidget(QLabel("Precomputed Tracks Cache (JSON):"))
        trk_row = QHBoxLayout()
        resolved_tracks = resolve_resource_path("data/tracks.json")
        default_tracks = (
            str(resolved_tracks)
            if resolved_tracks.exists()
            else str(get_writable_data_dir() / "tracks.json")
        )
        self.edit_tracks = QLineEdit(default_tracks)
        self.edit_tracks.textChanged.connect(self._refresh_tracks_status)
        btn_trk = QPushButton("Browse")
        btn_trk.clicked.connect(self._browse_tracks)
        trk_row.addWidget(self.edit_tracks, 1)
        trk_row.addWidget(btn_trk)
        layout.addLayout(trk_row)

        self.lbl_tracks_status = QLabel("Checking tracks...")
        self.lbl_tracks_status.setWordWrap(True)
        layout.addWidget(self.lbl_tracks_status)

        # YOLO options
        yolo_form = QFormLayout()
        self.combo_model = QComboBox()
        self.combo_model.setEditable(True)
        for m in ("models/yolo11s.pt", "models/yolo11n.pt", "models/yolov8n.pt"):
            resolved_m = resolve_resource_path(m)
            if resolved_m.exists():
                self.combo_model.addItem(str(resolved_m))
        if self.combo_model.count() == 0:
            self.combo_model.addItem("models/yolo11s.pt")
        yolo_form.addRow("YOLO Model:", self.combo_model)

        self.combo_imgsz = QComboBox()
        self.combo_imgsz.addItem("1280 px (Best Accuracy)", 1280)
        self.combo_imgsz.addItem("960 px (Balanced)", 960)
        self.combo_imgsz.addItem("640 px (Fastest)", 640)
        yolo_form.addRow("Input Size:", self.combo_imgsz)

        self.combo_device = QComboBox()
        if torch.cuda.is_available():
            self.combo_device.addItems(["cuda:0", "cpu"])
        else:
            self.combo_device.addItems(["cpu", "cuda:0"])
        yolo_form.addRow("Device:", self.combo_device)

        self.spin_conf = QDoubleSpinBox()
        self.spin_conf.setRange(0.10, 0.95)
        self.spin_conf.setSingleStep(0.05)
        self.spin_conf.setValue(0.35)
        yolo_form.addRow("Confidence:", self.spin_conf)
        layout.addLayout(yolo_form)

        self.btn_analyze = QPushButton("Analyze Video (Generate Tracks)")
        self.btn_analyze.setObjectName("analyzeBtn")
        self.btn_analyze.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_analyze.clicked.connect(self._on_analyze_clicked)
        layout.addWidget(self.btn_analyze)

        self.progress_analyze = QProgressBar()
        self.progress_analyze.setVisible(False)
        layout.addWidget(self.progress_analyze)

        return box

    def _build_rtsp_group(self) -> QGroupBox:
        box = QGroupBox("2. RTSP CAMERA SERVER")
        layout = QVBoxLayout(box)

        form = QFormLayout()
        self.spin_rtsp_port = QSpinBox()
        self.spin_rtsp_port.setRange(1024, 65535)
        self.spin_rtsp_port.setValue(8554)
        self.spin_rtsp_port.valueChanged.connect(self._update_endpoint_displays)
        form.addRow("RTSP Port:", self.spin_rtsp_port)

        self.edit_rtsp_path = QLineEdit("live")
        self.edit_rtsp_path.textChanged.connect(self._update_endpoint_displays)
        form.addRow("Stream Path:", self.edit_rtsp_path)
        layout.addLayout(form)

        chk_row = QHBoxLayout()
        self.chk_loop = QCheckBox("Loop Video")
        self.chk_loop.setChecked(True)
        self.chk_transcode = QCheckBox("H.264 NVENC")
        self.chk_transcode.setToolTip("Transcode to H.264 via NVIDIA GPU instead of -c copy")
        chk_row.addWidget(self.chk_loop)
        chk_row.addWidget(self.chk_transcode)
        layout.addLayout(chk_row)

        url_row = QHBoxLayout()
        self.edit_rtsp_url = QLineEdit()
        self.edit_rtsp_url.setReadOnly(True)
        self.btn_copy_rtsp = QPushButton("Copy")
        self.btn_copy_rtsp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_rtsp.clicked.connect(
            lambda: self._copy_endpoint(self.edit_rtsp_url.text(), self.btn_copy_rtsp, "Copy", "RTSP Link")
        )
        url_row.addWidget(self.edit_rtsp_url, 1)
        url_row.addWidget(self.btn_copy_rtsp)
        layout.addLayout(url_row)

        return box

    def _build_radar_group(self) -> QGroupBox:
        box = QGroupBox("3. TCM873 RADAR SERVER")
        layout = QVBoxLayout(box)
        form = QFormLayout()

        self.combo_protocol = QComboBox()
        self.combo_protocol.addItem("tcm873 (TCP Server - Official)", "tcm873")
        self.combo_protocol.addItem("tcm863_binary (UDP Legacy)", "tcm863_binary")
        self.combo_protocol.addItem("tcm863_json (UDP Debug)", "tcm863_json")
        self.combo_protocol.currentIndexChanged.connect(self._on_protocol_changed)
        form.addRow("Protocol:", self.combo_protocol)

        self.edit_radar_host = QLineEdit("127.0.0.1")
        self.edit_radar_host.setToolTip("Bind IP for TCM873 TCP server (127.0.0.1 or 0.0.0.0) or UDP target host")
        self.edit_radar_host.textChanged.connect(self._update_endpoint_displays)
        form.addRow("Host / IP:", self.edit_radar_host)

        self.spin_radar_port = QSpinBox()
        self.spin_radar_port.setRange(1024, 65535)
        self.spin_radar_port.setValue(50000)
        self.spin_radar_port.valueChanged.connect(self._update_endpoint_displays)
        form.addRow("Radar Port:", self.spin_radar_port)

        self.spin_rate_scale = QDoubleSpinBox()
        self.spin_rate_scale.setRange(0.25, 4.0)
        self.spin_rate_scale.setSingleStep(0.25)
        self.spin_rate_scale.setValue(1.0)
        self.spin_rate_scale.setSuffix("x")
        form.addRow("Playback Speed:", self.spin_rate_scale)
        layout.addLayout(form)

        self.chk_point_cloud = QCheckBox("Enable Point Cloud (TCM873 0xA99A)")
        self.chk_point_cloud.setChecked(False)
        layout.addWidget(self.chk_point_cloud)

        radar_addr_row = QHBoxLayout()
        self.edit_radar_address = QLineEdit()
        self.edit_radar_address.setReadOnly(True)
        self.btn_copy_radar = QPushButton("Copy")
        self.btn_copy_radar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_radar.clicked.connect(
            lambda: self._copy_endpoint(self.edit_radar_address.text(), self.btn_copy_radar, "Copy", "Radar Address")
        )
        radar_addr_row.addWidget(self.edit_radar_address, 1)
        radar_addr_row.addWidget(self.btn_copy_radar)
        layout.addLayout(radar_addr_row)

        return box

    def _build_calibration_group(self) -> QGroupBox:
        box = QGroupBox("4. ROAD CALIBRATION (SCOPE / ANALYZE)")
        form = QFormLayout(box)

        self.spin_min_dist = QDoubleSpinBox()
        self.spin_min_dist.setRange(1.0, 100.0)
        self.spin_min_dist.setValue(22.0)
        self.spin_min_dist.setSuffix(" m")
        form.addRow("Min Distance:", self.spin_min_dist)

        self.spin_max_dist = QDoubleSpinBox()
        self.spin_max_dist.setRange(20.0, 350.0)
        self.spin_max_dist.setValue(105.0)
        self.spin_max_dist.setSuffix(" m")
        self.spin_max_dist.valueChanged.connect(self._sync_radar_scope_geometry)
        form.addRow("Max Distance:", self.spin_max_dist)

        self.spin_road_width = QDoubleSpinBox()
        self.spin_road_width.setRange(3.0, 50.0)
        self.spin_road_width.setValue(14.0)
        self.spin_road_width.setSuffix(" m")
        self.spin_road_width.valueChanged.connect(self._sync_radar_scope_geometry)
        form.addRow("Road Width:", self.spin_road_width)

        self.spin_lanes = QSpinBox()
        self.spin_lanes.setRange(1, 8)
        self.spin_lanes.setValue(3)
        self.spin_lanes.valueChanged.connect(self._sync_radar_scope_geometry)
        form.addRow("Lane Count:", self.spin_lanes)

        return box

    def _log(self, message: str):
        self.log_text.appendPlainText(message)

    def _browse_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Input Video",
            str(Path.cwd()),
            "Video Files (*.mp4 *.avi *.mkv *.mov);;All Files (*)",
        )
        if path:
            self.edit_video.setText(path)
            # Suggest matching writable tracks path if default is used
            stem = Path(path).stem
            current_tracks = self.edit_tracks.text()
            if current_tracks.endswith("tracks.json") and stem != "sample":
                self.edit_tracks.setText(str(get_writable_data_dir() / f"{stem}_tracks.json"))

    def _browse_tracks(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Select Tracks Cache JSON",
            self.edit_tracks.text() or "data/tracks.json",
            "JSON Files (*.json);;All Files (*)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if path:
            self.edit_tracks.setText(path)

    def _on_protocol_changed(self):
        proto = self.combo_protocol.currentData()
        is_tcp = proto == "tcm873"
        self.chk_point_cloud.setEnabled(is_tcp)
        if is_tcp and self.spin_radar_port.value() == 9000:
            self.spin_radar_port.setValue(50000)
        elif not is_tcp and self.spin_radar_port.value() == 50000:
            self.spin_radar_port.setValue(9000)
        self._update_endpoint_displays()

    def _update_endpoint_displays(self):
        rtsp_port = self.spin_rtsp_port.value()
        rtsp_path = self.edit_rtsp_path.text().strip().lstrip("/") or "live"
        rtsp_url = f"rtsp://127.0.0.1:{rtsp_port}/{rtsp_path}"
        self.edit_rtsp_url.setText(rtsp_url)
        self.edit_top_rtsp.setText(rtsp_url)

        radar_host = self.edit_radar_host.text().strip() or "127.0.0.1"
        radar_port = self.spin_radar_port.value()
        proto = self.combo_protocol.currentData()
        scheme = "tcp" if proto == "tcm873" else "udp"
        radar_addr = f"{scheme}://{radar_host}:{radar_port}"
        self.edit_radar_address.setText(radar_addr)
        self.edit_top_radar.setText(radar_addr)

    def _copy_endpoint(self, text: str, button: QPushButton, default_text: str, label: str):
        QApplication.clipboard().setText(text)
        self._log(f"Copied {label}: {text}")
        button.setText("Copied!")
        QTimer.singleShot(1500, lambda: button.setText(default_text))

    def _sync_radar_scope_geometry(self):
        self.radar_scope.set_geometry_params(
            max_range_m=self.spin_max_dist.value(),
            road_width_m=self.spin_road_width.value(),
            lane_count=self.spin_lanes.value(),
        )

    def _refresh_tracks_status(self):
        tracks_path = self.edit_tracks.text().strip()
        if not tracks_path or not Path(tracks_path).exists():
            self._tracks_meta = None
            self.lbl_tracks_status.setText("No tracks cache yet — click 'Analyze Video' below to generate.")
            self.lbl_tracks_status.setStyleSheet("color: #f59e0b; font-size: 12px;")
            return

        meta = read_tracks_summary(tracks_path)
        if meta and meta["total_frames"] > 0:
            self._tracks_meta = meta
            self.lbl_tracks_status.setText(
                f"Ready: {meta['total_frames']} frames @ {meta['fps']:.1f} fps "
                f"({meta['duration_seconds']:.1f}s)"
            )
            self.lbl_tracks_status.setStyleSheet("color: #22c55e; font-size: 12px;")
            self.card_frame.set_value(f"0 / {meta['total_frames']}")
        else:
            self._tracks_meta = None
            self.lbl_tracks_status.setText("Invalid or empty tracks JSON file.")
            self.lbl_tracks_status.setStyleSheet("color: #ef4444; font-size: 12px;")

    def _set_controls_enabled(self, enabled: bool):
        for w in (
            self.edit_video,
            self.edit_tracks,
            self.combo_model,
            self.combo_imgsz,
            self.combo_device,
            self.spin_conf,
            self.spin_rtsp_port,
            self.edit_rtsp_path,
            self.chk_loop,
            self.chk_transcode,
            self.edit_radar_host,
            self.spin_radar_port,
            self.combo_protocol,
            self.spin_rate_scale,
            self.chk_point_cloud,
            self.spin_min_dist,
            self.spin_max_dist,
            self.spin_road_width,
            self.spin_lanes,
        ):
            w.setEnabled(enabled)

    def _on_analyze_clicked(self):
        if self._analyze_worker is not None and self._analyze_worker.isRunning():
            self.btn_analyze.setEnabled(False)
            self.btn_analyze.setText("Cancelling...")
            self._analyze_worker.request_cancel()
            return

        self._start_analysis()

    def _start_analysis(self):
        video_path = self.edit_video.text().strip()
        output_path = self.edit_tracks.text().strip()

        if not video_path or not Path(video_path).exists():
            QMessageBox.warning(self, "Missing Video", f"Video file not found:\n{video_path}")
            return
        if not output_path:
            QMessageBox.warning(self, "Missing Output", "Please specify an output tracks JSON path.")
            return

        config = SimulatorConfig(
            model_path=self.combo_model.currentText().strip(),
            device=self.combo_device.currentText(),
            conf_threshold=self.spin_conf.value(),
            imgsz=int(self.combo_imgsz.currentData()),
            road_min_dist_m=self.spin_min_dist.value(),
            road_max_dist_m=self.spin_max_dist.value(),
            road_width_m=self.spin_road_width.value(),
            lane_count=self.spin_lanes.value(),
        )

        self._set_controls_enabled(False)
        self.btn_toggle_sim.setEnabled(False)
        self.btn_analyze.setText("Cancel Analysis")
        self.progress_analyze.setVisible(True)
        self.progress_analyze.setValue(0)
        self.card_status.set_value("ANALYZING", "#38bdf8")
        self._log(f"Starting YOLO analysis on {video_path} -> {output_path} ({config.device})...")

        self._analyze_worker = AnalyzeWorker(video_path, output_path, config, parent=self)
        self._analyze_worker.progress.connect(self._on_analyze_progress)
        self._analyze_worker.completed.connect(self._on_analyze_completed)
        self._analyze_worker.cancelled.connect(self._on_analyze_cancelled)
        self._analyze_worker.error.connect(self._on_analyze_error)
        self._analyze_worker.start()

    def _on_analyze_progress(self, current: int, total: int, target_count: int):
        pct = int((current / max(1, total)) * 100)
        self.progress_analyze.setValue(pct)
        self.progress_analyze.setFormat(f"{pct}% ({current}/{total} frames, {target_count} targets)")
        self.card_frame.set_value(f"{current} / {total}")
        self.card_targets.set_value(str(target_count))

    def _on_analyze_completed(self, metadata: dict):
        self._cleanup_analyze_ui()
        self._refresh_tracks_status()
        self._log(f"Analysis complete: {metadata.get('total_frames', 0)} frames saved.")
        if self._pending_start_after_analyze:
            self._pending_start_after_analyze = False
            self._start_simulation()

    def _on_analyze_cancelled(self):
        self._pending_start_after_analyze = False
        self._cleanup_analyze_ui()
        self._log("Video analysis cancelled by user.")

    def _on_analyze_error(self, msg: str):
        self._pending_start_after_analyze = False
        self._cleanup_analyze_ui()
        self._log(f"Analysis error: {msg}")
        QMessageBox.critical(self, "Analysis Error", msg)

    def _cleanup_analyze_ui(self):
        self._set_controls_enabled(True)
        self.btn_toggle_sim.setEnabled(True)
        self.btn_analyze.setEnabled(True)
        self.btn_analyze.setText("Analyze Video (Generate Tracks)")
        self.progress_analyze.setVisible(False)
        self.card_status.set_value("IDLE", "#94a3b8")

    def _on_toggle_simulation(self):
        if self._sim_worker is not None and self._sim_worker.isRunning():
            self._stop_simulation()
        else:
            self._start_simulation()

    def _start_simulation(self):
        video_path = self.edit_video.text().strip()
        tracks_path = self.edit_tracks.text().strip()

        if not video_path or not Path(video_path).exists():
            QMessageBox.warning(self, "Missing Video", f"Video file not found:\n{video_path}")
            return

        if not tracks_path or not Path(tracks_path).exists():
            reply = QMessageBox.question(
                self,
                "Tracks Cache Missing",
                f"Tracks file not found at:\n{tracks_path}\n\n"
                "Run YOLO video analysis now and start streaming once finished?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._pending_start_after_analyze = True
                self._start_analysis()
            return

        self._set_controls_enabled(False)
        self.btn_analyze.setEnabled(False)
        self.btn_toggle_sim.setText("■  Stop Simulation")
        self.btn_toggle_sim.setObjectName("primaryStop")
        self.btn_toggle_sim.style().unpolish(self.btn_toggle_sim)
        self.btn_toggle_sim.style().polish(self.btn_toggle_sim)
        self.card_status.set_value("STARTING", "#f59e0b")

        rtsp_port = self.spin_rtsp_port.value()
        rtsp_path = self.edit_rtsp_path.text().strip().lstrip("/") or "live"
        radar_host = self.edit_radar_host.text().strip() or "127.0.0.1"
        radar_port = self.spin_radar_port.value()
        protocol = self.combo_protocol.currentData()
        loop = self.chk_loop.isChecked()
        transcode = self.chk_transcode.isChecked()
        rate_scale = self.spin_rate_scale.value()
        lane_count = self.spin_lanes.value()
        include_pc = self.chk_point_cloud.isChecked()

        self._sim_worker = SimulationWorker(
            video_path=video_path,
            tracks_path=tracks_path,
            rtsp_port=rtsp_port,
            rtsp_path=rtsp_path,
            radar_host=radar_host,
            radar_port=radar_port,
            protocol_name=protocol,
            loop=loop,
            transcode=transcode,
            rate_scale=rate_scale,
            lane_count=lane_count,
            include_point_cloud=include_pc,
            parent=self,
        )
        self._sim_worker.started_ok.connect(self._on_sim_started)
        self._sim_worker.telemetry.connect(self._on_telemetry)
        self._sim_worker.finished_clean.connect(self._on_sim_finished)
        self._sim_worker.error.connect(self._on_sim_error)

        self._start_preview_if_enabled(video_path, self.edit_rtsp_url.text())
        self._sim_worker.start()

    def _start_preview_if_enabled(self, video_path: str, rtsp_url: str):
        self._stop_preview_worker()
        mode = self.combo_preview_mode.currentData()
        if mode == "off":
            self.video_preview.show_placeholder("Headless mode active — RTSP & UDP streaming in background")
            return

        self._preview_worker = PreviewWorker(
            video_path=video_path,
            rtsp_url=rtsp_url,
            mode=mode,
            draw_boxes=self.chk_draw_boxes.isChecked(),
            parent=self,
        )
        self._preview_worker.frame_ready.connect(self.video_preview.set_frame)
        self._preview_worker.status_message.connect(self._log)
        if self._sim_worker is not None:
            self._sim_worker.attach_preview_worker(self._preview_worker)
        self._preview_worker.start()

    def _stop_preview_worker(self):
        if self._sim_worker is not None:
            self._sim_worker.attach_preview_worker(None)
        if self._preview_worker is not None:
            self._preview_worker.stop()
            self._preview_worker.wait(2000)
            self._preview_worker = None

    def _on_preview_mode_changed(self):
        if self._sim_worker is not None and self._sim_worker.isRunning():
            self._start_preview_if_enabled(
                self.edit_video.text().strip(),
                self.edit_rtsp_url.text(),
            )

    def _on_draw_boxes_toggled(self, checked: bool):
        if self._preview_worker is not None:
            self._preview_worker.set_draw_boxes(checked)

    def _on_sim_started(self, rtsp_url: str):
        self.card_status.set_value("STREAMING", "#22c55e")
        self._log(
            f"Simulation active -> RTSP: {rtsp_url} | "
            f"Radar: {self.edit_radar_address.text()} "
            f"({self.combo_protocol.currentData()})"
        )

    def _on_telemetry(self, info: dict):
        total_frames = self._tracks_meta["total_frames"] if self._tracks_meta else "?"
        frame_id = info.get("frame_id", 0)
        targets = info.get("targets", [])

        self.card_frame.set_value(f"{frame_id} / {total_frames}")
        self.card_packets.set_value(str(info.get("packets", 0)))
        self.card_targets.set_value(str(len(targets)))
        self.card_clients.set_value(str(info.get("clients", 0)))
        self.card_loop.set_value(f"#{info.get('loop_count', 0) + 1}")

        if info.get("sample_payload"):
            self.lbl_last_packet.setText(f"Last Packet: {info['sample_payload']}")

        self.radar_scope.set_targets(targets)
        self._update_targets_table(targets)

    def _update_targets_table(self, targets: List):
        self.targets_table.setRowCount(len(targets))
        for row, raw_tgt in enumerate(targets):
            tgt = _extract_target_fields(raw_tgt)
            speed = tgt["speed_kmh"]
            values = [
                str(tgt["id"]),
                str(tgt["class"]).upper(),
                f"{tgt['y']:.1f}",
                f"{tgt['x']:.1f}",
                f"{speed:.1f}",
                str(tgt["lane"]),
                f"{tgt['azimuth_deg']:.1f}",
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == 4:
                    item.setForeground(speed_to_qcolor(speed))
                self.targets_table.setItem(row, col, item)

    def _stop_simulation(self):
        self.btn_toggle_sim.setEnabled(False)
        self.card_status.set_value("STOPPING", "#f59e0b")
        self._stop_preview_worker()
        if self._sim_worker is not None:
            self._sim_worker.request_stop()
            self._sim_worker.wait(3000)
        self._reset_sim_ui()
        self._log("Simulation stopped.")

    def _on_sim_finished(self):
        self._stop_preview_worker()
        self._reset_sim_ui()
        self._log("Simulation playback completed.")

    def _on_sim_error(self, msg: str):
        self._stop_preview_worker()
        self._reset_sim_ui()
        self._log(f"Simulation error: {msg}")
        QMessageBox.critical(self, "Simulation Error", msg)

    def _reset_sim_ui(self):
        self._set_controls_enabled(True)
        self.btn_analyze.setEnabled(True)
        self.btn_toggle_sim.setEnabled(True)
        self.btn_toggle_sim.setText("▶  Start Simulation")
        self.btn_toggle_sim.setObjectName("primaryStart")
        self.btn_toggle_sim.style().unpolish(self.btn_toggle_sim)
        self.btn_toggle_sim.style().polish(self.btn_toggle_sim)
        self.card_status.set_value("IDLE", "#94a3b8")
        self.card_clients.set_value("0")
        self.radar_scope.clear_targets()
        self.targets_table.setRowCount(0)
        self.video_preview.show_placeholder("Select a video and click Start Simulation to begin")

    def closeEvent(self, event):
        if self._analyze_worker is not None and self._analyze_worker.isRunning():
            self._analyze_worker.request_cancel()
            self._analyze_worker.wait(3000)
        self._stop_preview_worker()
        if self._sim_worker is not None and self._sim_worker.isRunning():
            self._sim_worker.request_stop()
            self._sim_worker.wait(3000)
        event.accept()


def launch_gui():
    """Starts the PySide6 Desktop GUI application."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())
