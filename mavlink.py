"""Read and change the drone's MAVLink output IP (the ground-station address).

The drone sends its MAVLink data to one fixed IP address. After moving to
another network that address must be changed. The GUI does this by running
two shell commands on the drone over SSH. The exact commands are stored in
commands.json (not hard-coded here), in an optional section like this:

    "mavlink": {
        "read_command": "<shell command that prints the current output IP>",
        "set_command":  "<shell command containing {ip}>",
        "port": 14550
    }

This file has no GUI code: it only checks and prepares text.
"""

import ipaddress
import re
import shlex

DEFAULT_PORT = 14550


def mavlink_settings(commands):
    """Return {"read_command", "set_command", "port"} from the loaded commands.json.

    A missing section gives empty commands and the default port ("not
    configured yet"). A clearly broken section raises ValueError.
    """
    section = commands.get("mavlink") if isinstance(commands, dict) else None
    settings = {"read_command": "", "set_command": "", "port": DEFAULT_PORT}
    if section is None:
        return settings
    if not isinstance(section, dict):
        raise ValueError('commands.json: "mavlink" must be an object with '
                         'read_command, set_command and port.')

    # Commands that are not text are simply treated as "not set".
    for key in ("read_command", "set_command"):
        value = section.get(key)
        if isinstance(value, str):
            settings[key] = value.strip()

    # The set command needs a place where the new IP goes.
    if settings["set_command"] and "{ip}" not in settings["set_command"]:
        raise ValueError('commands.json: mavlink set_command must contain {ip} '
                         'where the new IP address goes.')

    # The port is optional. If it is given, it must be a sensible number.
    if "port" in section:
        port = section["port"]
        # bool is a kind of int in Python (True == 1), so exclude it by hand.
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("commands.json: mavlink port must be a whole number "
                             "between 1 and 65535.")
        settings["port"] = port
    return settings


def is_configured(settings):
    """True when both the read and the set command are filled in."""
    return bool(settings.get("read_command")) and bool(settings.get("set_command"))


def check_ip(text):
    """Return the cleaned IPv4 address, or raise ValueError in plain English."""
    cleaned = str(text).strip()
    example = "e.g. 192.168.1.20"
    if not cleaned:
        raise ValueError(f"Please type an IP address, {example}.")
    try:
        address = ipaddress.ip_address(cleaned)
    except ValueError:
        raise ValueError(f"'{cleaned}' is not a valid IPv4 address, {example}.") from None
    if address.version != 4:
        raise ValueError(f"'{cleaned}' is an IPv6 address, which is not a valid "
                         f"IPv4 address, {example}.")
    if address.is_unspecified:
        raise ValueError("0.0.0.0 is not a valid IPv4 address for the ground "
                         f"station, {example}.")
    if address == ipaddress.IPv4Address("255.255.255.255"):
        raise ValueError("255.255.255.255 is a broadcast address, not a valid IPv4 "
                         f"address for one computer, {example}.")
    if address.is_multicast:
        raise ValueError(f"'{cleaned}' is a multicast address, not a valid IPv4 "
                         f"address for one computer, {example}.")
    return str(address)


def build_set_command(settings, ip):
    """Return the set command with every {ip} replaced by the checked, quoted IP."""
    safe_ip = shlex.quote(check_ip(ip))
    # str.replace (not str.format): the command may contain other { } braces,
    # for example in an awk or sed script.
    return settings["set_command"].replace("{ip}", safe_ip)


def parse_current_ip(output):
    """Return the first valid IPv4 address in the read command's output, or None."""
    # Find anything that looks like four numbers separated by dots ...
    for candidate in re.findall(r"\d{1,3}(?:\.\d{1,3}){3}", output or ""):
        # ... and keep only the ones that really are IPv4 addresses (not 999.1.1.1).
        try:
            return str(ipaddress.IPv4Address(candidate))
        except ValueError:
            continue
    return None


def demo_answers():
    """Example output of the read command, used by the offline demo."""
    return "udp out 192.168.1.20:14550"
