#!/bin/bash
set -e

# --- Configuration ---
SRCDIR="$(dirname "$0")"
INSTALLDIR="/opt/docker-logs"
SYSTEMD_DIR="/etc/systemd/system"
PYTHON_BIN="/usr/bin/python3"
VENV_DIR="$INSTALLDIR/venv"

# --- Create installation directory ---
echo "[+] Creating $INSTALLDIR..."
sudo mkdir -p "$INSTALLDIR"
sudo cp "$SRCDIR/docker_to_zabbix.py" "$INSTALLDIR/"

# Optionally copy .env file if present
echo "[+] Copying .env file if exists..."
if [ -f "$SRCDIR/.env" ]; then
    sudo cp "$SRCDIR/.env" "$INSTALLDIR/"
fi

sudo chown -R $USER "$INSTALLDIR"

# --- Setup Python virtual environment ---
echo "[+] Setting up Python virtual environment..."
sudo apt-get update
sudo apt-get install -y python3-venv git
if [ ! -d "$VENV_DIR" ]; then
    sudo -u $USER $PYTHON_BIN -m venv "$VENV_DIR"
fi

# --- Install required python libraries in venv ---
echo "[+] Installing Python libraries into venv..."
source "$VENV_DIR/bin/activate"
"$VENV_DIR/bin/pip" install --upgrade pip
"$VENV_DIR/bin/pip" install docker python-dotenv python-dateutil
deactivate

# --- Install zabbix-sender binary ---
echo "[+] Installing zabbix-sender..."
sudo apt-get install -y zabbix-sender

# --- Deploy systemd service and timer files ---
echo "[+] Installing systemd service and timer..."
sudo cp "$SRCDIR/docker_to_zabbix.service" "$SYSTEMD_DIR/"
sudo cp "$SRCDIR/docker_to_zabbix.timer" "$SYSTEMD_DIR/"

sudo systemctl daemon-reload
sudo systemctl enable docker_to_zabbix.timer
sudo systemctl start docker_to_zabbix.timer

# --- Provide status output ---
echo "[+] Systemd services status:"
systemctl status docker_to_zabbix.timer --no-pager
systemctl status docker_to_zabbix.service --no-pager || true

echo "[+] Done. Ensure you have configured your .env file in $INSTALLDIR/.env."
echo "[+] Logs and state will be created in /tmp/."
