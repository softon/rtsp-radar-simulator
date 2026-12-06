#!/usr/bin/env bash
# Interactive wizard launcher for RTSP & TCM873 Radar Simulator

set -u

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

# Colors
BOLD="\033[1m"
CYAN="\033[0;36m"
GREEN="\033[0;32m"
YELLOW="\033[0;33m"
RED="\033[0;31m"
DIM="\033[2m"
RESET="\033[0m"

# Locate runner: prefer .venv Python, fallback to standalone executable or system python3
if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
    RUNNER=("$ROOT_DIR/.venv/bin/python" "-m" "simulator.cli")
    RUNNER_LABEL="Python (.venv)"
elif [ -x "$ROOT_DIR/dist/rtsp-radar-simulator/rtsp-radar-simulator" ]; then
    RUNNER=("$ROOT_DIR/dist/rtsp-radar-simulator/rtsp-radar-simulator")
    RUNNER_LABEL="Standalone Executable"
elif command -v python3 >/dev/null 2>&1; then
    RUNNER=("python3" "-m" "simulator.cli")
    RUNNER_LABEL="System python3"
else
    echo -e "${RED}Error: Neither .venv/bin/python nor standalone executable was found.${RESET}"
    exit 1
fi

prompt_default() {
    local prompt_text="$1"
    local default_val="$2"
    local result
    read -r -p "$(echo -e "${CYAN}${prompt_text}${RESET} [${DIM}${default_val}${RESET}]: ")" result
    if [ -z "$result" ]; then
        echo "$default_val"
    else
        echo "$result"
    fi
}

choose_video() {
    local default_vid="sample.mp4"
    local mp4s=()
    while IFS= read -r -d '' f; do
        mp4s+=("${f#./}")
    done < <(find . -maxdepth 2 -type f \( -iname "*.mp4" -o -iname "*.avi" -o -iname "*.mkv" \) -print0 | sort -z)

    if [ ${#mp4s[@]} -gt 0 ]; then
        echo -e "${DIM}Available videos:${RESET}" >&2
        local i=1
        for v in "${mp4s[@]}"; do
            echo -e "  ${YELLOW}$i)${RESET} $v" >&2
            i=$((i + 1))
        done
        default_vid="${mp4s[0]}"
        local choice
        choice=$(prompt_default "Select video number or enter path" "$default_vid")
        if [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le ${#mp4s[@]} ]; then
            echo "${mp4s[$((choice - 1))]}"
            return
        fi
        echo "$choice"
    else
        prompt_default "Input video path" "$default_vid"
    fi
}

choose_protocol() {
    echo -e "${DIM}Radar protocols:${RESET}" >&2
    echo -e "  ${YELLOW}1)${RESET} tcm873        (Official TCM873 TCP Server, default port 50000)" >&2
    echo -e "  ${YELLOW}2)${RESET} tcm863_binary (Legacy TCM863 UDP Binary, default port 9000)" >&2
    echo -e "  ${YELLOW}3)${RESET} tcm863_json   (UDP JSON Debug, default port 9000)" >&2
    local pchoice
    pchoice=$(prompt_default "Choose protocol [1-3]" "1")
    case "$pchoice" in
        2|tcm863_binary) echo "tcm863_binary" ;;
        3|tcm863_json)   echo "tcm863_json" ;;
        *)               echo "tcm873" ;;
    esac
}

run_analyze() {
    echo -e "\n${BOLD}=== 1. Analyze Video (YOLO + ByteTrack) ===${RESET}"
    local video
    video=$(choose_video)
    if [ ! -f "$video" ]; then
        echo -e "${RED}Video file not found: $video${RESET}"
        return 1
    fi

    local stem
    stem="$(basename "${video%.*}")"
    local default_out="data/tracks.json"
    if [ "$stem" != "sample" ]; then
        default_out="data/${stem}_tracks.json"
    fi
    local output
    output=$(prompt_default "Output tracks JSON path" "$default_out")

    local default_model="models/yolo11s.pt"
    [ ! -f "$default_model" ] && default_model="models/yolo11n.pt"
    local model device imgsz conf
    model=$(prompt_default "YOLO model path" "$default_model")
    device=$(prompt_default "Device (cuda:0 / cpu)" "cuda:0")
    imgsz=$(prompt_default "Inference size (1280 / 960 / 640)" "1280")
    conf=$(prompt_default "Confidence threshold" "0.35")

    echo -e "\n${GREEN}Running:${RESET} ${RUNNER[*]} analyze -i \"$video\" -o \"$output\" -m \"$model\" -d \"$device\" --imgsz \"$imgsz\" --conf \"$conf\"\n"
    "${RUNNER[@]}" analyze -i "$video" -o "$output" -m "$model" -d "$device" --imgsz "$imgsz" --conf "$conf"
}

run_play_cli() {
    echo -e "\n${BOLD}=== 2. Start RTSP & Radar Simulator (CLI) ===${RESET}"
    local video
    video=$(choose_video)
    local stem
    stem="$(basename "${video%.*}")"
    local default_tracks="data/tracks.json"
    if [ "$stem" != "sample" ] && [ -f "data/${stem}_tracks.json" ]; then
        default_tracks="data/${stem}_tracks.json"
    fi
    local tracks
    tracks=$(prompt_default "Tracks JSON path" "$default_tracks")

    if [ ! -f "$tracks" ]; then
        echo -e "${YELLOW}Tracks cache not found at '$tracks'.${RESET}"
        local do_analyze
        do_analyze=$(prompt_default "Analyze '$video' first? (y/n)" "y")
        if [[ "$do_analyze" =~ ^[Yy] ]]; then
            "${RUNNER[@]}" analyze -i "$video" -o "$tracks" || return 1
        else
            return 1
        fi
    fi

    local protocol default_port radar_host radar_port rtsp_port rtsp_path loop_ans loop_flag
    protocol=$(choose_protocol)
    default_port=$([ "$protocol" = "tcm873" ] && echo "50000" || echo "9000")

    rtsp_port=$(prompt_default "RTSP server port" "8554")
    rtsp_path=$(prompt_default "RTSP stream path" "live")
    radar_host=$(prompt_default "Radar host/IP (127.0.0.1 or 0.0.0.0)" "127.0.0.1")
    radar_port=$(prompt_default "Radar port" "$default_port")
    loop_ans=$(prompt_default "Loop video continuously? (y/n)" "y")
    loop_flag=$([[ "$loop_ans" =~ ^[Yy] ]] && echo "--loop" || echo "--no-loop")

    echo -e "\n${GREEN}Starting simulator...${RESET}"
    echo -e "  RTSP URL : ${CYAN}rtsp://127.0.0.1:${rtsp_port}/${rtsp_path}${RESET}"
    echo -e "  Radar    : ${YELLOW}$([ "$protocol" = "tcm873" ] && echo tcp || echo udp)://${radar_host}:${radar_port}${RESET} (${protocol})\n"

    "${RUNNER[@]}" play \
        -i "$video" \
        -t "$tracks" \
        --rtsp-port "$rtsp_port" \
        --rtsp-path "$rtsp_path" \
        --radar-host "$radar_host" \
        --radar-port "$radar_port" \
        --protocol "$protocol" \
        "$loop_flag"
}

run_gui() {
    echo -e "\n${BOLD}=== 3. Launching Desktop GUI ===${RESET}"
    "${RUNNER[@]}" gui
}

run_listen() {
    echo -e "\n${BOLD}=== 4. Listen / Inspect Live Radar Packets ===${RESET}"
    local protocol default_port host port
    protocol=$(choose_protocol)
    default_port=$([ "$protocol" = "tcm873" ] && echo "50000" || echo "9000")
    host=$(prompt_default "Radar host/IP" "127.0.0.1")
    port=$(prompt_default "Radar port" "$default_port")

    echo -e "\n${GREEN}Starting listener on ${host}:${port} (${protocol})...${RESET}\n"
    "${RUNNER[@]}" listen --host "$host" --port "$port" --protocol "$protocol"
}

run_view() {
    echo -e "\n${BOLD}=== 5. Visual Sensor Fusion Viewer (RTSP + Bounding Boxes) ===${RESET}"
    local rtsp_url protocol default_port radar_host radar_port
    rtsp_url=$(prompt_default "RTSP URL" "rtsp://127.0.0.1:8554/live")
    protocol=$(choose_protocol)
    default_port=$([ "$protocol" = "tcm873" ] && echo "50000" || echo "9000")
    radar_host=$(prompt_default "Radar host/IP" "127.0.0.1")
    radar_port=$(prompt_default "Radar port" "$default_port")

    echo -e "\n${GREEN}Opening fusion viewer...${RESET}\n"
    "${RUNNER[@]}" view --rtsp-url "$rtsp_url" --radar-host "$radar_host" --radar-port "$radar_port" --protocol "$protocol"
}

run_build() {
    echo -e "\n${BOLD}=== 6. Build Standalone Ubuntu Executable ===${RESET}"
    if [ -x "$ROOT_DIR/scripts/build_ubuntu.sh" ]; then
        "$ROOT_DIR/scripts/build_ubuntu.sh"
    else
        echo -e "${RED}Build script not found at scripts/build_ubuntu.sh${RESET}"
        return 1
    fi
}

print_banner() {
    echo -e "${CYAN}${BOLD}"
    echo "============================================================"
    echo "       RTSP & TCM873 Radar Simulator — Quick Wizard"
    echo -e "============================================================${RESET}"
    echo -e "  Runner: ${GREEN}${RUNNER_LABEL}${RESET}"
    echo ""
    echo -e "  ${YELLOW}1)${RESET} Analyze video (YOLO + ByteTrack -> tracks JSON)"
    echo -e "  ${YELLOW}2)${RESET} Run Simulator (CLI mode: RTSP + Radar Server)"
    echo -e "  ${YELLOW}3)${RESET} Launch Desktop GUI (Recommended)"
    echo -e "  ${YELLOW}4)${RESET} Listen / Inspect Radar Packets (CLI test client)"
    echo -e "  ${YELLOW}5)${RESET} Visual Fusion Viewer (RTSP + Bounding Boxes demo)"
    echo -e "  ${YELLOW}6)${RESET} Build Standalone Ubuntu Executable"
    echo -e "  ${YELLOW}0)${RESET} Exit"
    echo ""
}

# Allow direct CLI shortcut e.g. `./run.sh 3` or `./run.sh gui`
if [ $# -ge 1 ]; then
    case "$1" in
        1|analyze) run_analyze ;;
        2|play|cli) run_play_cli ;;
        3|gui) run_gui ;;
        4|listen) run_listen ;;
        5|view) run_view ;;
        6|build) run_build ;;
        *)
            echo "Usage: $0 [1|analyze | 2|play | 3|gui | 4|listen | 5|view | 6|build]"
            exit 1
            ;;
    esac
    exit $?
fi

while true; do
    print_banner
    read -r -p "$(echo -e "${BOLD}Choose an option [1-6, 0 to exit]: ${RESET}")" choice
    case "$choice" in
        1) run_analyze ;;
        2) run_play_cli ;;
        3) run_gui ;;
        4) run_listen ;;
        5) run_view ;;
        6) run_build ;;
        0|q|Q|exit)
            echo -e "${DIM}Goodbye.${RESET}"
            exit 0
            ;;
        *)
            echo -e "${RED}Invalid option: '$choice'. Please choose 0-6.${RESET}"
            ;;
    esac
    echo ""
    read -r -p "$(echo -e "${DIM}Press Enter to return to the menu...${RESET}")" _
done
