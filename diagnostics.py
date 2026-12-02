"""Settings, command definitions and small helpers used by gtk_app.py."""

import csv
import json
import os
import re
import shlex
import tempfile
from contextlib import contextmanager
from pathlib import Path


APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "config.json"
COMMANDS_FILE = APP_DIR / "commands.json"
CONTAINER_LIST = 'docker ps --format "{{.Names}}|{{.Status}}"'


def endpoint_file():
    """Where the last used user + IP are remembered (~/.local/state/...)."""
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "OmniQuadGUI" / "connection.json"


def foxglove_file():
    """Where the Foxglove topic list is remembered (~/.local/state/...)."""
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "OmniQuadGUI" / "foxglove.json"


def read_settings(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


MAX_RECENT_IPS = 3     # how many drone IPs the login window remembers


def clean_recent_ips(value):
    """Turn the stored "recent_ips" value into a clean list of IP texts.

    Anything that is not a list is ignored.  Inside a list we keep only
    non-empty texts, without spaces around them and without duplicates.
    The result is never longer than MAX_RECENT_IPS.
    """
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, str) and item.strip() and item.strip() not in result:
            result.append(item.strip())
    return result[:MAX_RECENT_IPS]


def remembered_ips(endpoint):
    """All recent IPs in a connection.json dict, the saved "ip" first.

    Files written by older versions only have "ip" (no "recent_ips"), so
    that IP is counted as the newest recent one and is never lost.
    """
    ips = []
    if isinstance(endpoint.get("ip"), str):
        ips.append(endpoint["ip"])
    if isinstance(endpoint.get("recent_ips"), list):
        ips.extend(endpoint["recent_ips"])
    return clean_recent_ips(ips)


def load_config(path=CONFIG_FILE, state_path=None):
    # ros_setup: ROS setup.bash for the local Foxglove bridge ("" = find
    # it automatically in /opt/ros, see local_bridge.py).
    # ros_workspaces: extra ROS workspaces the local Foxglove bridge always
    # sources (e.g. the one with px4_msgs), see local_bridge.py.
    settings = dict(user="rock", ip="", dry_run=True, demo_user="demo", demo_password="demo",
                    ros_setup="", ros_workspaces=[])
    stored = read_settings(path)
    for key, default in settings.items():
        if isinstance(stored.get(key), type(default)):
            settings[key] = stored[key]
    # Keep only real text entries in the workspace list.
    settings["ros_workspaces"] = [w for w in settings["ros_workspaces"]
                                  if isinstance(w, str) and w.strip()]
    endpoint = read_settings(state_path or endpoint_file())
    if all(isinstance(endpoint.get(k), str) and endpoint[k].strip() for k in ("user", "ip")):
        settings.update(user=endpoint["user"], ip=endpoint["ip"])
    # The recent IPs are read on their own: they work even if the file
    # has no user / ip (and old files without them simply give []).
    settings["recent_ips"] = remembered_ips(endpoint)
    return settings


@contextmanager
def atomic_text_file(path, encoding):
    path = Path(path)
    temporary = tempfile.NamedTemporaryFile(
        dir=path.parent, prefix="." + path.name + ".", mode="w", encoding=encoding,
        newline="", delete=False)
    try:
        with temporary as output:
            yield output
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def save_endpoint(user, host, path=None):
    host = host.strip()           # " 10.0.0.1 " and "10.0.0.1" are the same IP
    path = path or endpoint_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Newest IP first, then the older ones from the existing file
    # (including its "ip", for files written by older versions).
    # clean_recent_ips() removes duplicates and keeps only 3.
    old_ips = remembered_ips(read_settings(path))
    recent_ips = clean_recent_ips([host] + old_ips)
    with atomic_text_file(path, "utf-8") as output:
        json.dump({"user": user, "ip": host, "recent_ips": recent_ips},
                  output, ensure_ascii=False)


def clean_topic_list(value):
    """Keep only topic names (texts starting with "/") from a stored list.

    Anything that is not a list gives []; duplicates are dropped and the
    order is kept.
    """
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, str) and item.startswith("/") and item not in result:
            result.append(item)
    return result


def load_foxglove_state(path=None):
    """Read foxglove.json: known topics, when they were fetched, whitelist, best-effort topics.

    A missing or damaged file (or wrong types inside) gives empty values.
    """
    data = read_settings(path or foxglove_file())
    fetched = data.get("fetched")
    return {"known_topics": clean_topic_list(data.get("known_topics")),
            "fetched": fetched if isinstance(fetched, str) else "",
            "whitelist": clean_topic_list(data.get("whitelist")),
            # Old files have no "best_effort": that simply means none.
            "best_effort": clean_topic_list(data.get("best_effort"))}


def save_foxglove_state(known_topics, fetched, whitelist, best_effort=(), path=None):
    """Write foxglove.json (the folder is created if needed)."""
    path = Path(path or foxglove_file())
    path.parent.mkdir(parents=True, exist_ok=True)
    with atomic_text_file(path, "utf-8") as output:
        json.dump({"known_topics": clean_topic_list(list(known_topics)),
                   "fetched": fetched if isinstance(fetched, str) else "",
                   "whitelist": clean_topic_list(list(whitelist)),
                   "best_effort": clean_topic_list(list(best_effort))},
                  output, ensure_ascii=False)


def export_csv(path, columns, rows):
    with atomic_text_file(path, "utf-8-sig") as output:
        writer = csv.writer(output)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["'" + cell if cell.lstrip().startswith(("=", "+", "-", "@"))
                             else cell for cell in row])


class CommandConfigError(ValueError):
    """An action in commands.json cannot be loaded."""


def load_commands(path=COMMANDS_FILE):
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CommandConfigError(f"Could not read {path.name}: {error}") from error
    container = config.get("container_name") if isinstance(config, dict) else None
    if not isinstance(container, str) or not container.strip():
        raise CommandConfigError("commands.json requires a non-empty container_name.")
    for group in ("host_buttons", "terminal_buttons"):
        if not isinstance(config.get(group), list):
            raise CommandConfigError(f"commands.json requires a {group} list.")
        for index, item in enumerate(config[group]):
            if not isinstance(item, dict) or any(
                not isinstance(item.get(key), str) or not item[key].strip() for key in ("action", "label")
            ):
                raise CommandConfigError(f"commands.json: {group}[{index}] requires a label and an action.")
            if "command" in item and not isinstance(item["command"], str):
                raise CommandConfigError(f"commands.json: {group}[{index}].command must be text.")
    # Optional: a program that runs on THIS computer (the Foxglove bridge).
    local = config.get("local_bridge")
    if local is not None:
        if not isinstance(local, dict) or any(
            not isinstance(local.get(key), str) or not local[key].strip() for key in ("name", "command")
        ):
            raise CommandConfigError("commands.json: local_bridge requires a name and a command.")
    return config


def topic_list_command(commands):
    if not isinstance(commands, dict):
        raise ValueError("commands.json must contain an object.")
    container = commands.get("container_name")
    buttons = commands.get("terminal_buttons")
    if not isinstance(buttons, list):
        raise ValueError("Configure terminal_buttons in commands.json.")
    command = next((item.get("command") for item in buttons if isinstance(item, dict)
                    and item.get("action") == "list_topics"), None)
    if not isinstance(container, str) or not container or not isinstance(command, str) or not command:
        raise ValueError("Configure container_name and list_topics in commands.json.")
    # An interactive bash loads the same ROS setup as the container terminal.
    return shlex.join(["docker", "exec", "--", container, "bash", "-ic", command])


def topic_names(output):
    """Ignore shell startup messages, empty lines and duplicate topic names."""
    return list(dict.fromkeys(line for line in map(str.strip, output.splitlines())
                              if re.fullmatch(r"(?:/[A-Za-z_][A-Za-z_0-9]*)+", line)))
