# docker_to_zabbix

Collects logs from specified Docker containers and sends them to Zabbix as aggregated log items using systemd timer/service automation.

## Features
- Periodically collects Docker container logs
- Aggregates and forwards logs to Zabbix via `zabbix_sender`
- Configurable via external `.env` file
- Robust locking and state management
- Easy installation and service via provided script

## Requirements
- Ubuntu 24.04
- Docker installed and running
- Zabbix server ready to receive logs

## Installation
1. **Clone or copy this directory** to your server.
2. Ensure your `.env` file is present and configured (see below).
3. Run the installation script:
   ```sh
   sudo bash install_docker_to_zabbix.sh
   ```
   This will:
   - Install Python dependencies and `zabbix-sender`
   - Deploy the Python script, service, and timer
   - Start and enable the timer for periodic log shipping

## Configuration
Create and edit `/opt/docker-logs/.env` with environment variables:

```
DOCKER_CONTAINER_NAMES=container1,container2
ZABBIX_SERVER=your.zabbix.server
ZABBIX_PORT=10051
ZABBIX_HOST_IN_ZABBIX=Docker Host
ZABBIX_AGGREGATED_ITEM_KEY=docker.logs.aggregated
ZABBIX_SENDER_PATH=/usr/bin/zabbix_sender
LOG_LOOKBACK_SECONDS=60
STATE_DIR=/tmp/docker_zabbix_log_states
LOCK_FILE=/tmp/docker_zabbix_script.lock
```
- Adjust as needed for your containers and Zabbix settings.
- All logs for the specified containers will be sent under the aggregated key.

## Service Management
- To check status:
  ```sh
  systemctl status docker_to_zabbix.timer
  systemctl status docker_to_zabbix.service
  ```
- To start/stop manually:
  ```sh
  sudo systemctl start docker_to_zabbix.service
  sudo systemctl stop docker_to_zabbix.timer
  ```
- To reload after making service/timer changes:
  ```sh
  sudo systemctl daemon-reload
  ```

## Troubleshooting
- Ensure all configuration variables are correct and required binaries are installed.
- Check journal logs:
  ```sh
  journalctl -u docker_to_zabbix.service
  ```
- Make sure Docker and Zabbix systems are accessible.
- Review `/tmp/docker_zabbix_log_states/*.state` files for last log timestamps.

## Uninstallation
To remove the service and timer:
```sh
sudo systemctl stop docker_to_zabbix.timer
sudo systemctl disable docker_to_zabbix.timer
sudo rm /etc/systemd/system/docker_to_zabbix.*
sudo systemctl daemon-reload
```

## License
MIT (or specify your own license)

---
Project by Sheldon. Contributions and feedback welcome.
