#!/usr/bin/env bash
# =============================================================
# Asset Assessment Management System - WSL Start Script
# 資產評估管理系統 - WSL 啟動腳本
# =============================================================
set -euo pipefail

# ---------- Colors & helpers ----------
RED='\033[0;31m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

info()    { echo -e "${CYAN}[INFO]${NC} $*"; }
error()   { echo -e "${RED}[ERR]${NC}  $*"; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV_DIR="$SCRIPT_DIR/.venv"

# ---------- Check virtual environment ----------
if [ ! -d "$VENV_DIR" ]; then
    error "Virtual environment not found at .venv/"
    echo "  Please run setup_wsl.sh first:"
    echo "    bash setup_wsl.sh"
    exit 1
fi

# Activate venv
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

# ---------- Banner ----------
echo ""
echo "=========================================="
echo "  資產評估管理系統 - WSL 啟動"
echo "  Asset Assessment Management System"
echo "=========================================="
echo ""
echo -e "  ${GREEN}Access URL:${NC}  http://localhost:8501"
echo ""

# ---------- Launch Streamlit ----------
info "Starting Streamlit..."
exec streamlit run streamlit_dashboard.py --server.headless true --server.port 8501
