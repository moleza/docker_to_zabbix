#!/usr/bin/env python3

import docker
import os
import sys
import time
import datetime
import fcntl
from pathlib import Path
import subprocess
from dotenv import load_dotenv
import dateutil.parser

# --- Configuration ---
load_dotenv()

DOCKER_CONTAINER_NAMES = os.getenv('DOCKER_CONTAINER_NAMES', '').split(',')
DOCKER_CONTAINER_NAMES = [name.strip() for name in DOCKER_CONTAINER_NAMES if name.strip()]

ZABBIX_SERVER = os.getenv('ZABBIX_SERVER', '127.0.0.1')
ZABBIX_PORT = int(os.getenv('ZABBIX_PORT', 10051))
ZABBIX_HOST_IN_ZABBIX = os.getenv('ZABBIX_HOST_IN_ZABBIX', 'Docker Host')
# New: The single Zabbix item key for all logs from the listed containers
ZABBIX_AGGREGATED_ITEM_KEY = os.getenv('ZABBIX_AGGREGATED_ITEM_KEY') # e.g., docker.logs.propcal_aggregated

ZABBIX_SENDER_PATH = os.getenv('ZABBIX_SENDER_PATH', '/usr/bin/zabbix_sender')

STATE_DIR = Path(os.getenv('STATE_DIR', '/tmp/docker_zabbix_log_states'))
LOCK_FILE = Path(os.getenv('LOCK_FILE', '/tmp/docker_zabbix_script.lock'))
LOG_LOOKBACK_SECONDS = int(os.getenv('LOG_LOOKBACK_SECONDS', 60))

# --- Helper Functions ( 그대로 유지 - Keep these as they were in the previous version) ---
def acquire_lock(lock_file_path: Path):
    """Acquire an exclusive lock or exit if already locked."""
    try:
        lock_file = open(lock_file_path, 'w')
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock_file.write(str(os.getpid()))
        lock_file.flush()
        return lock_file
    except IOError:
        pid = ""
        try:
            with open(lock_file_path, 'r') as f_pid:
                pid = f_pid.read().strip()
            if pid:
                pid = f" (PID: {pid})"
        except IOError:
            pass
        print(f"{datetime.datetime.now().isoformat()}: Script is already running{pid}. Exiting.")
        sys.exit(1)

def release_lock(lock_file_handle):
    """Release the lock and close the lock file."""
    if lock_file_handle:
        fcntl.flock(lock_file_handle.fileno(), fcntl.LOCK_UN)
        lock_file_handle.close()
        try:
            os.remove(LOCK_FILE)
        except OSError:
            pass

def get_last_timestamp(state_file_path: Path) -> float:
    """Reads the last Unix timestamp from the state file."""
    if state_file_path.exists():
        try:
            return float(state_file_path.read_text().strip())
        except ValueError:
            print(f"{datetime.datetime.now().isoformat()}: Warning: Could not parse timestamp from {state_file_path}. Using default lookback.")
    return time.time() - LOG_LOOKBACK_SECONDS

def save_last_timestamp(state_file_path: Path, timestamp: float):
    """Saves the last Unix timestamp to the state file."""
    try:
        state_file_path.parent.mkdir(parents=True, exist_ok=True)
        state_file_path.write_text(str(timestamp))
    except Exception as e:
        print(f"{datetime.datetime.now().isoformat()}: Error saving state to {state_file_path}: {e}", file=sys.stderr)

def sanitize_container_name(name: str) -> str:
    """Sanitizes container name for state file naming (not for Zabbix key in this version)."""
    name = name.lstrip('/')
    sanitized = "".join(c if c.isalnum() or c in ['_', '.', '-'] else '_' for c in name)
    if not sanitized and name:
        return "unknown_container_name"
    return sanitized if sanitized else "empty_container_name"

def escape_zabbix_plain_text_value(value_str: str) -> str:
    """Escapes backslashes and double quotes for Zabbix plain text sender protocol."""
    return value_str.replace('\\', '\\\\').replace('"', '\\"')

def send_data_to_zabbix_plain_text(plain_text_lines_batch, config):
    """Sends data to Zabbix using zabbix_sender CLI with plain text input."""
    if not plain_text_lines_batch:
        return

    input_data_str = "\n".join(plain_text_lines_batch) + "\n"
    current_time_str = datetime.datetime.now().isoformat()
    try:
        print(f"{current_time_str}: Sending {len(plain_text_lines_batch)} item(s) (plain text) to Zabbix via {config['sender_path']} CLI.")
        completed_process = subprocess.run(
            [config['sender_path'], '-z', config['server'], '-p', str(config['port']), '-i', '-'],
            input=input_data_str,
            text=True,
            capture_output=True,
            check=True,
            timeout=30
        )
        if "failed: 0" not in completed_process.stdout:
             print(f"{current_time_str}: Warning: zabbix_sender may not have processed all items successfully (plain text). Output: {completed_process.stdout.strip()}")
        else:
             print(f"{current_time_str}: Successfully sent data. Zabbix_sender info: {completed_process.stdout.strip()}")
        if completed_process.stderr:
             print(f"{current_time_str}: Zabbix_sender errors (plain text): {completed_process.stderr.strip()}", file=sys.stderr)

    except subprocess.CalledProcessError as e:
        print(f"{current_time_str}: Error sending plain text data with zabbix_sender: {e}", file=sys.stderr)
        print(f"zabbix_sender stdout: {e.stdout.strip()}", file=sys.stderr)
        print(f"zabbix_sender stderr: {e.stderr.strip()}", file=sys.stderr)
    except subprocess.TimeoutExpired:
        print(f"{current_time_str}: Timeout sending plain text data with zabbix_sender.", file=sys.stderr)
    except FileNotFoundError:
        print(f"{current_time_str}: Error: zabbix_sender executable not found at {config['sender_path']}", file=sys.stderr)
    except Exception as e:
        print(f"{current_time_str}: An unexpected error occurred with zabbix_sender (plain text): {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
# --- End Helper Functions ---

def main():
    script_start_time_str = datetime.datetime.now().isoformat()
    if not DOCKER_CONTAINER_NAMES or all(not name for name in DOCKER_CONTAINER_NAMES):
        print(f"{script_start_time_str}: Error: DOCKER_CONTAINER_NAMES environment variable is not set or contains only empty names.")
        sys.exit(1)

    if not ZABBIX_AGGREGATED_ITEM_KEY:
        print(f"{script_start_time_str}: Error: ZABBIX_AGGREGATED_ITEM_KEY environment variable is not set. This key is required for aggregated logging.")
        sys.exit(1)

    lock_handle = acquire_lock(LOCK_FILE)
    
    try:
        client = docker.from_env()
        script_run_utc_dt = datetime.datetime.now(datetime.timezone.utc)
        script_run_unix_ts = script_run_utc_dt.timestamp()
        
        zabbix_config = {
            "server": ZABBIX_SERVER,
            "port": ZABBIX_PORT,
            "sender_path": ZABBIX_SENDER_PATH
        }

        # The single item key to be used for all containers
        fixed_item_key = ZABBIX_AGGREGATED_ITEM_KEY
        print(f"DEBUG: Aggregating logs to Zabbix Host: '{ZABBIX_HOST_IN_ZABBIX}', Item Key: '{fixed_item_key}'")

        for container_name_or_id in DOCKER_CONTAINER_NAMES:
            current_processing_time_str = datetime.datetime.now().isoformat()
            print(f"{current_processing_time_str}: Processing container for aggregation: {container_name_or_id}")
            try:
                container = client.containers.get(container_name_or_id)
            except docker.errors.NotFound:
                print(f"{current_processing_time_str}: Warning: Container '{container_name_or_id}' not found. Skipping.")
                continue
            except docker.errors.APIError as e:
                print(f"{current_processing_time_str}: Error connecting to Docker or getting container '{container_name_or_id}': {e}. Skipping.")
                continue

            container_actual_name = container.name
            # Sanitize name for state file, not for Zabbix key anymore in this aggregated setup
            sanitized_name_for_statefile = sanitize_container_name(container_actual_name) 
            if not sanitized_name_for_statefile:
                print(f"{current_processing_time_str}: Warning: Skipping container '{container_actual_name}' due to empty sanitized name for state file.")
                continue
            
            state_file = STATE_DIR / f"{sanitized_name_for_statefile}.state" # State is still per container
            last_run_timestamp_unix = get_last_timestamp(state_file)
            
            zabbix_plain_text_lines_batch = []
            max_log_timestamp_this_run_unix = last_run_timestamp_unix

            try:
                since_display_dt = datetime.datetime.fromtimestamp(last_run_timestamp_unix, tz=datetime.timezone.utc)
                
                print(f"{current_processing_time_str}: Fetching logs for {container_actual_name} "
                      f"since {since_display_dt.isoformat()} (Unix: {last_run_timestamp_unix}) "
                      f"until {script_run_utc_dt.isoformat()} (Unix: {script_run_unix_ts})")

                log_stream = container.logs(
                    since=int(last_run_timestamp_unix),
                    until=int(script_run_unix_ts),
                    timestamps=True,
                    stream=False,
                    tail='all'
                )
                decoded_logs = log_stream.decode('utf-8', errors='replace').splitlines()

                for log_entry_line in decoded_logs:
                    if not log_entry_line.strip():
                        continue
                    
                    try:
                        timestamp_str, message = log_entry_line.split(" ", 1)
                        log_dt_utc = dateutil.parser.isoparse(timestamp_str)
                        log_full_unix_ts = log_dt_utc.timestamp()

                        if log_full_unix_ts > last_run_timestamp_unix:
                            # Prepend container name to the actual message
                            message_with_container_name = f"[{container_actual_name}] {message}"
                            escaped_message = escape_zabbix_plain_text_value(message_with_container_name)
                            
                            # Use the fixed aggregated item key
                            plain_text_item = f'{ZABBIX_HOST_IN_ZABBIX} {fixed_item_key} "{escaped_message}"'
                            zabbix_plain_text_lines_batch.append(plain_text_item)
                            
                            if log_full_unix_ts > max_log_timestamp_this_run_unix:
                                max_log_timestamp_this_run_unix = log_full_unix_ts
                    except ValueError:
                        print(f"{current_processing_time_str}: Warning: Could not parse timestamp from log line: '{log_entry_line[:100]}'. Sending as is.")
                        message_with_container_name = f"[{container_actual_name}] {log_entry_line}" # Prepend container name
                        escaped_log_entry = escape_zabbix_plain_text_value(message_with_container_name)
                        plain_text_item = f'{ZABBIX_HOST_IN_ZABBIX} {fixed_item_key} "{escaped_log_entry}"'
                        zabbix_plain_text_lines_batch.append(plain_text_item)

                if zabbix_plain_text_lines_batch:
                    send_data_to_zabbix_plain_text(zabbix_plain_text_lines_batch, zabbix_config)
                else:
                    print(f"{current_processing_time_str}: No new logs found for {container_actual_name}.")

                if not decoded_logs or not zabbix_plain_text_lines_batch: 
                     save_last_timestamp(state_file, script_run_unix_ts)
                else:
                     save_last_timestamp(state_file, max_log_timestamp_this_run_unix + 0.000001)
                     
            except docker.errors.APIError as e:
                print(f"{current_processing_time_str}: Error fetching logs for container '{container_actual_name}': {e}", file=sys.stderr)
            except UnicodeDecodeError as e:
                print(f"{current_processing_time_str}: Unicode decode error processing logs for {container_actual_name}: {e}. Check log encoding.", file=sys.stderr)
            except Exception as e:
                print(f"{current_processing_time_str}: An unexpected error occurred processing logs for {container_actual_name}: {e}", file=sys.stderr)
                import traceback
                traceback.print_exc()
    
    except docker.errors.DockerException as e:
        print(f"{datetime.datetime.now().isoformat()}: Critical Docker Error: Could not connect to Docker. Is Docker running and accessible? Error: {e}", file=sys.stderr)
    except Exception as e:
        print(f"{datetime.datetime.now().isoformat()}: A critical error occurred in main function: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
    finally:
        release_lock(lock_handle)
        print(f"{datetime.datetime.now().isoformat()}: Script finished.")

if __name__ == "__main__":
    main()