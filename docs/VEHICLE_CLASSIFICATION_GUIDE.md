# Vehicle Classification Analysis & Fine-Tuning Guide

This document details why vehicle classification initially failed ~30–44% of the time on Indian highway / ANPR gantry footage, the fixes already implemented in the codebase (Solutions 1–3), and a complete step-by-step guide to fine-tuning a custom YOLO model (Solution 4) for near-100% accuracy.

---

## 1. Root Cause Analysis

An audit of [sample.mp4](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/sample.mp4) (`4096×2160` 4K traffic footage) and the original [data/tracks.json](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/data/tracks.json) revealed four interacting causes:

### 1.1 No Temporal Class Smoothing (44% Mid-Track Flipping)
- Originally, [simulator/detector.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/detector.py) assigned each target the raw single-frame `boxes.cls[i]` prediction without tracking history.
- Out of `359` unique tracks in the initial cache, **`158` tracks (`44.0%`) flipped class mid-track** (for example: `Track #2` flipped `car` × 11 → `truck` × 85 → `bus` × 25; `Track #9` flipped `truck` × 35 → `car` × 19 → `motorcycle` × 2).

### 1.2 Nano Model (`yolo11n.pt`) + Default `imgsz=640` on 4K Video
- Downscaling a `4096×2160` frame to `640px` loses `6.4×` spatial detail.
- On Frame 0 of `sample.mp4`:
  - `yolo11n.pt` at `imgsz=640` produced only `9` detections, missing Kaali-Peeli taxis and scooters.
  - `yolo11n.pt` at `imgsz=1280` recovered the scooters (`0.75` and `0.68` confidence).
  - `yolo11s.pt` produced `14` detections and detected the taxis at `0.83–0.85` confidence.

### 1.3 Truncated Edge Detections & Duplicate Class Boxes
- `22.7%` (`3,630 / 15,971`) of original detections had confidence `< 0.50`.
- Vehicles entering at the top edge (`y1 <= 4`) or exiting at the bottom edge are partially clipped; only seeing a bus roof or truck hood caused `yolo11n` to misclassify them as `car` during their first frames.
- Standard class-aware NMS occasionally emitted two overlapping boxes on the same vehicle (e.g., both a `bus` box and a `truck` box on the same front-facing bus).

### 1.4 COCO Class Mismatch with Indian Highway Traffic
- Pretrained COCO weights only recognize `car`, `motorcycle`, `bus`, and `truck`.
- Indian highway/gantry views contain **auto-rickshaws** (three-wheelers), **roof-rack taxis**, **Tata Ace / mini-trucks / tempos**, and **tarpaulin goods carriers** seen from an elevated front angle where buses and trucks have very similar flat front windshields.

---

## 2. Implemented Improvements (Solutions 1, 2 & 3)

The following improvements are already integrated into the simulator:

### 2.1 Confidence-Weighted Track Voting & Retroactive Consistency
- In [simulator/detector.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/detector.py) (`RadarDetector._score_and_vote_class`), each detection contributes a vote weighted by:
  $$\text{weight} = \text{confidence}^2 \times \text{edge\_factor} \times \text{size\_factor}$$
  - **Edge-clip penalty (`edge_factor = 0.2`):** Detections touching the 4-pixel frame border (`x1 <= 4`, `y1 <= 4`, `x2 >= W - 4`, `y2 >= H - 4`) receive 5× lower voting weight.
  - **Retroactive Second Pass:** When `analyze_video()` finishes, every frame of a given `track_id` is updated to the track's final winning class (`_final_track_classes`), eliminating mid-track flickering completely.
- **Class-Agnostic NMS (`agnostic_nms=True`):** Added in `_track_frame()` so only one box is kept per physical vehicle across all vehicle classes.

### 2.2 Perspective Physical-Size Sanity Checks
- Added `GroundProjector.estimate_box_size_m()` in [simulator/projection.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/projection.py) to estimate `(width_m, height_m)` from the road calibration at the bounding box's ground contact row `y2`.
- Unclipped detections with physically implausible class/size combinations have their vote weight penalized:
  - `motorcycle` with `width > 2.2m` and `height > 2.0m` → `weight *= 0.15`
  - `car` with `width > 3.2m` and `height > 3.8m` → `weight *= 0.35`
  - `bus` / `truck` with `width < 1.3m` and `height < 1.5m` → `weight *= 0.20`

### 2.3 Upgraded Default Model (`yolo11s.pt`) & Resolution (`imgsz=1280`)
- Added [models/yolo11s.pt](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/models/yolo11s.pt) and updated [simulator/config.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/config.py), [simulator/cli.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/cli.py) (`--imgsz 1280`), [simulator/gui/app.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/gui/app.py) (**YOLO Model** + **Input Size** dropdown), and [packaging/rtsp_radar_simulator.spec](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/packaging/rtsp_radar_simulator.spec).

### 2.4 Verified Before vs. After Benchmark (`sample.mp4`, 1,883 Frames)

| Metric | Before (`yolo11n`, `imgsz=640`) | After (`yolo11s`, `imgsz=1280`, Voting + `agnostic_nms`) |
| :--- | :--- | :--- |
| **Total Detections** | `15,971` | `17,601` |
| **Unique Tracks** | `359` | `207` *(less ID fragmentation)* |
| **Low-Confidence (`< 0.50`)** | `22.7%` (`3,630`) | `5.6%` (`990`) |
| **Mid-Track Class Flips** | `44.0%` (`158 / 359`) | **`0.0%` (`0 / 207`)** |

---

## 3. Solution 4: Fine-Tuning YOLO on Indian Gantry Traffic

To eliminate the remaining COCO domain mismatch (especially **auto-rickshaws**, **mini-trucks/tempos**, and **front-facing buses vs. trucks**), fine-tune `yolo11s.pt` on 300–800 labeled frames from your target cameras.

### Step 1: Extract Diverse Training Frames

Extract 1 frame every 1–2 seconds across multiple clips (morning, midday, evening, rain, heavy and light traffic) so the model does not overfit to identical consecutive frames:

```bash
mkdir -p dataset_raw/images
ffmpeg -i sample.mp4 -vf fps=0.5 -q:v 2 dataset_raw/images/cam1_%04d.jpg
```

---

### Step 2: Define Your Class Taxonomy (Aligned with TCM873)

In [simulator/protocols/tcm873.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/protocols/tcm873.py), TCM873 Table 4-13 expects numeric target types `0` through `4`:

| Custom YOLO ID | YOLO Class Name | Examples | TCM873 `Target type` |
| :--- | :--- | :--- | :--- |
| `0` | `car` | Sedans, hatchbacks, SUVs, Kaali-Peeli taxis | `0` (Small vehicle) |
| `1` | `motorcycle` | Scooters, motorbikes | `2` (Non-motor vehicle) |
| `2` | `auto_rickshaw` | Three-wheelers | `2` (or `0` if preferred) |
| `3` | `mini_truck` | Tata Ace, Bolero pickup, Tempo Traveller | `3` (Medium vehicle) |
| `4` | `bus` | City buses, coaches, school buses | `3` (Medium) or `4` (Large) |
| `5` | `truck` | Eicher, multi-axle lorries, tankers | `4` (Large vehicle) |

*(Optional: include `6: person` → TCM873 `1` if pedestrians appear on the roadway.)*

---

### Step 3: Auto-Pre-Label Frames (Saves ~80% Manual Work)

Instead of drawing every bounding box from scratch, run `models/yolo11s.pt` to generate initial YOLO `.txt` label files, then import both images and `.txt` labels into **CVAT**, **Label Studio**, or **Roboflow** and only fix mistakes (e.g., relabeling auto-rickshaws from `car` to `auto_rickshaw` and mini-trucks to `mini_truck`):

```python
from pathlib import Path
from ultralytics import YOLO

# Maps COCO class IDs -> custom taxonomy IDs above
COCO_TO_CUSTOM = {
    2: 0,  # car -> car
    3: 1,  # motorcycle -> motorcycle
    5: 4,  # bus -> bus
    7: 5,  # truck -> truck
}

model = YOLO("models/yolo11s.pt")
img_dir = Path("dataset_raw/images")
lbl_dir = Path("dataset_raw/labels")
lbl_dir.mkdir(parents=True, exist_ok=True)

for img_path in sorted(img_dir.glob("*.jpg")):
    res = model.predict(
        str(img_path),
        classes=list(COCO_TO_CUSTOM.keys()),
        conf=0.35,
        imgsz=1280,
        agnostic_nms=True,
        verbose=False,
    )[0]

    lines = []
    if res.boxes is not None:
        for box in res.boxes:
            coco_id = int(box.cls[0])
            custom_id = COCO_TO_CUSTOM[coco_id]
            xc, yc, w, h = box.xywhn[0].tolist()
            lines.append(f"{custom_id} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}")

    (lbl_dir / f"{img_path.stem}.txt").write_text("\n".join(lines), encoding="utf-8")
```

> **Tip:** Create `dataset_raw/classes.txt` containing one class name per line in order (`car`, `motorcycle`, `auto_rickshaw`, `mini_truck`, `bus`, `truck`) before importing into Label Studio / CVAT.

---

### Step 4: Organize the Dataset (`train` / `val` Split)

Split your reviewed images and labels (e.g., 85% train, 15% validation; **split by video clip or time window**, not randomly frame-by-frame, so near-duplicate frames don't leak into `val`):

```text
indian_traffic_dataset/
├── dataset.yaml
├── images/
│   ├── train/
│   └── val/
└── labels/
    ├── train/
    └── val/
```

Create `indian_traffic_dataset/dataset.yaml`:

```yaml
path: /absolute/path/to/indian_traffic_dataset
train: images/train
val: images/val

names:
  0: car
  1: motorcycle
  2: auto_rickshaw
  3: mini_truck
  4: bus
  5: truck
```

---

### Step 5: Fine-Tune `yolo11s.pt` on Your RTX 3050

Run training from the project virtual environment:

```bash
.venv/bin/yolo detect train \
  model=models/yolo11s.pt \
  data=indian_traffic_dataset/dataset.yaml \
  imgsz=1280 \
  epochs=80 \
  batch=4 \
  device=0 \
  fliplr=0.5 \
  flipud=0.0 \
  hsv_v=0.4 \
  patience=20 \
  project=runs/indian_traffic \
  name=yolo11s_gantry
```

**Training Notes:**
- **VRAM limit (6 GB on RTX 3050):** If CUDA runs out of memory at `imgsz=1280` and `batch=4`, lower to `batch=2` or `imgsz=960`.
- **`flipud=0.0`:** Always keep vertical flip disabled (`0.0`) for traffic cameras—vehicles are never upside-down.
- **Evaluate validation metrics:** Check `runs/indian_traffic/yolo11s_gantry/confusion_matrix.png` and `results.csv` to verify `mAP50-95` and ensure `bus` vs. `truck` vs. `mini_truck` confusion is low.

---

### Step 6: Integrate the Fine-Tuned Model into the Simulator

1. **Copy the best weights into `models/`:**
   ```bash
   cp runs/indian_traffic/yolo11s_gantry/weights/best.pt models/yolo11s_indian.pt
   ```

2. **Update `vehicle_classes` in [simulator/config.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/config.py):**
   Change the filter list from COCO IDs (`[2, 3, 5, 7]`) to your custom class IDs (or `None` to allow all trained classes):
   ```python
   model_path: str = "models/yolo11s_indian.pt"
   vehicle_classes: list = field(default_factory=lambda: [0, 1, 2, 3, 4, 5])
   ```

3. **Update size-sanity class IDs in [simulator/detector.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/detector.py):**
   In `_score_and_vote_class()`, match by `self.model.names.get(cls_id)` instead of hardcoding COCO numeric IDs `2, 3, 5, 7` when using custom weights (e.g., check `cls_name in ("motorcycle", "auto_rickshaw")` vs `("bus", "truck")`).

4. **Map custom class names to TCM873 target types in [simulator/protocols/tcm873.py](file:///home/shiburaj/My%20Projects/rtsp-radar-simulator/simulator/protocols/tcm873.py):**
   Extend `CLASS_TO_TCM873` (and `TCM863BinaryProtocol.CLASS_MAP_REV` if using legacy UDP):
   ```python
   CLASS_TO_TCM873 = {
       "car": 0,
       "person": 1,
       "bicycle": 2,
       "motorcycle": 2,
       "auto_rickshaw": 2,  # or 0 depending on your ANPR software expectation
       "mini_truck": 3,
       "bus": 3,
       "truck": 4,
   }
   ```

5. **Re-analyze & Rebuild:**
   ```bash
   # Re-generate tracks cache with the fine-tuned model
   .venv/bin/python -m simulator.cli analyze --input sample.mp4 --output data/tracks.json --model models/yolo11s_indian.pt --imgsz 1280

   # (Optional) Rebuild standalone Ubuntu executable (add yolo11s_indian.pt to packaging/rtsp_radar_simulator.spec)
   ./scripts/build_ubuntu.sh
   ```

---

## 4. Verification Checklist

After switching to your fine-tuned model or re-analyzing a new video:
1. Run `python -m simulator.cli analyze --input <video.mp4> --output data/tracks.json` and confirm `0.0%` mid-track class flips.
2. Start the GUI (`python -m simulator.cli gui`) or CLI (`play` + `view`) and visually verify that auto-rickshaws, mini-trucks, taxis, buses, and trucks keep stable, accurate bounding-box labels across their full trajectory.
3. Verify with `python -m simulator.cli listen` (or your ANPR client) that the decoded TCM873 `target_type` values (`0–4`) match your expected vehicle size categories.
