"""Local HTTP controller for an IT8613E fan using its firmware's automatic curve."""

import argparse
from dataclasses import asdict, dataclass, replace
from datetime import datetime, time as wall_time
import fcntl
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

LOG = logging.getLogger("blfand")
PROFILES = ("firmware", "schedule", "day", "night")
MAX_REQUEST = 8192
CPU_WORKER = """
import hashlib, os, sys, time
parent, duration = map(int, sys.argv[1:])
os.nice(10)
deadline = time.monotonic() + duration
while time.monotonic() < deadline and os.getppid() == parent:
    hashlib.pbkdf2_hmac('sha256', b'blfan', b'cpu-test', 25000)
"""


@dataclass(frozen=True)
class Settings:
    timezone: str = "UTC"
    day_start: str = "08:00"
    night_start: str = "22:00"
    day_pwm: int = 102
    night_pwm: int = 0
    stress_seconds: int = 30
    stress_limit: int = 80
    stress_workers: int = 2

    def update(self, values):
        if not isinstance(values, dict) or set(values) - asdict(self).keys():
            raise ValueError("Unknown settings")
        result = replace(self, **values)
        try:
            ZoneInfo(result.timezone)
            for value in (result.day_start, result.night_start):
                if not re.fullmatch(r"\d{2}:\d{2}", value):
                    raise ValueError
                wall_time.fromisoformat(value)
        except (TypeError, ValueError, ZoneInfoNotFoundError) as err:
            raise ValueError("Use an IANA timezone and times in HH:MM format") from err
        if result.day_start == result.night_start:
            raise ValueError("Day and night start times must differ")
        for key, low, high in (
            ("day_pwm", 0, 255),
            ("night_pwm", 0, 255),
            ("stress_seconds", 5, 180),
            ("stress_limit", 60, 90),
            ("stress_workers", 1, 16),
        ):
            value = getattr(result, key)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{key} must be an integer between {low} and {high}")
        return result

    def active_profile(self, selected, now=None):
        if selected != "schedule":
            return selected
        now = now or datetime.now(ZoneInfo(self.timezone))
        current = now.strftime("%H:%M")
        start, end = self.day_start, self.night_start
        in_day = (
            start <= current < end if start < end else current >= start or current < end
        )
        return "day" if in_day else "night"


class Hardware:
    def __init__(self, sysfs, channel):
        self.sysfs = sysfs
        self.channel = channel

    def fan(self):
        matches = []
        for hw in sorted((self.sysfs / "class/hwmon").glob("hwmon*")):
            try:
                if (hw / "name").read_text().strip() == "it8613":
                    matches.append(hw.resolve(strict=True))
            except FileNotFoundError:
                continue
        if len(matches) != 1:
            raise OSError("Expected one it8613 hwmon device")
        return matches[0]

    def fan_file(self, hw, suffix):
        return hw / f"pwm{self.channel}_{suffix}"

    @staticmethod
    def device_path(hw):
        return str(hw.parent.parent)

    def temperature(self):
        temperatures = []
        for hw in sorted((self.sysfs / "class/hwmon").glob("hwmon*")):
            try:
                name = (hw / "name").read_text().strip()
                if name not in ("coretemp", "k10temp"):
                    continue
                for path in hw.glob("temp*_input"):
                    value = read_int(path) / 1000
                    if 0 < value < 130:
                        temperatures.append(value)
            except (OSError, ValueError):
                continue
        return max(temperatures, default=None)

    def rpm(self, hw):
        return read_int(hw / f"fan{self.channel}_input")


def read_int(path):
    return int(path.read_text().strip())


def atomic_json(path, value):
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as file:
        json.dump(value, file)
        file.flush()
        os.fsync(file.fileno())
    temp.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class Controller:
    def __init__(self, hardware, state_dir, boot_id):
        self.hardware = hardware
        self.boot_id = boot_id
        self.settings_path = state_dir / "settings.json"
        self.override_path = state_dir / "override.json"
        saved = (
            json.loads(self.settings_path.read_text())
            if self.settings_path.exists()
            else {}
        )
        self.device_id = saved.get("id") or str(uuid.uuid4())
        self.settings = Settings().update(saved.get("settings", {}))
        self.selected = saved.get("profile", "firmware")
        if self.selected not in PROFILES:
            raise ValueError("Invalid saved profile")
        self.save(self.settings, self.selected)
        self.lock = threading.RLock()
        self.workers = []
        self.deadline = 0.0
        self.stress_result = "idle"
        self.stress_peak = None
        self.state = {}
        # Recover an interrupted override before evaluating the configured profile.
        if self.override_path.exists():
            try:
                self.restore()
            except (OSError, ValueError) as err:
                LOG.warning("Pending firmware restoration: %s", err)

    def save(self, settings, profile):
        atomic_json(
            self.settings_path,
            {
                "id": self.device_id,
                "profile": profile,
                "settings": asdict(settings),
            },
        )

    def override(self):
        if not self.override_path.exists():
            return None
        saved = json.loads(self.override_path.read_text())
        if saved["boot"] != self.boot_id:
            self.override_path.unlink()
            return None
        return saved

    def restore(self):
        saved = self.override()
        if saved is None:
            return
        hw = self.hardware.fan()
        if (
            self.hardware.device_path(hw) != saved["path"]
            or self.hardware.channel != saved["channel"]
        ):
            raise OSError("Original fan is unavailable for restoration")
        path = self.hardware.fan_file(hw, "auto_start")
        current = read_int(path)
        if current == saved["original"]:
            self.override_path.unlink()
            return
        if current not in (saved["previous"], saved["target"]):
            raise OSError(
                "Fan setting changed externally; restore firmware value before continuing"
            )
        if read_int(self.hardware.fan_file(hw, "enable")) != 2:
            raise OSError("Automatic fan control must be active for restoration")
        path.write_text(f"{saved['original']}\n")
        if read_int(path) != saved["original"]:
            raise OSError("Firmware PWM restore did not take effect")
        self.override_path.unlink()

    def apply(self, hw, requested):
        mode = read_int(self.hardware.fan_file(hw, "enable"))
        if mode != 2:
            raise OSError("Fan must be in automatic mode (pwm enable = 2)")
        path = self.hardware.fan_file(hw, "auto_start")
        current = read_int(path)
        saved = self.override()
        if saved is not None and (
            saved["path"] != self.hardware.device_path(hw)
            or saved["channel"] != self.hardware.channel
            or current not in (saved["previous"], saved["target"])
        ):
            raise OSError("Fan provider changed or another program modified it")
        original = saved["original"] if saved is not None else current
        target = max(original, requested)
        if target == original:
            self.restore()
        elif target != current:
            atomic_json(
                self.override_path,
                {
                    "boot": self.boot_id,
                    "path": self.hardware.device_path(hw),
                    "channel": self.hardware.channel,
                    "original": original,
                    "previous": current,
                    "target": target,
                },
            )
            path.write_text(f"{target}\n")
            if read_int(path) != target:
                raise OSError("PWM did not accept the requested value")
        return read_int(path)

    def stop_stress(self, result):
        for worker in self.workers:
            if worker.poll() is None:
                worker.terminate()
        for worker in self.workers:
            try:
                worker.wait(timeout=1)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
        self.workers.clear()
        self.stress_result = result

    def tick(self):
        with self.lock:
            self._tick()

    def _tick(self):
        temperature = self.hardware.temperature()
        active = self.settings.active_profile(self.selected)
        rpm = None
        pwm = None
        error = None
        try:
            hw = self.hardware.fan()
            rpm = self.hardware.rpm(hw)
            if temperature is None or rpm <= 0:
                raise OSError(
                    "A valid CPU temperature and positive fan RPM are required"
                )
            if self.workers:
                self.stress_peak = max(temperature, self.stress_peak or temperature)
                if temperature >= self.settings.stress_limit:
                    self.stop_stress("temperature limit")
                elif time.monotonic() >= self.deadline:
                    self.stop_stress("completed")
                elif any(worker.poll() is not None for worker in self.workers):
                    self.stop_stress("worker exited")
            requested = getattr(self.settings, f"{active}_pwm", 0)
            if self.workers:
                requested = max(requested, self.settings.day_pwm)
            pwm = self.apply(hw, requested)
        except (OSError, ValueError) as err:
            error = str(err)
            if self.workers:
                self.stop_stress("telemetry or fan control lost")
            try:
                self.restore()
            except (OSError, ValueError) as restore_error:
                error = f"{error}. Restore pending: {restore_error}"
        self.state = {
            "api_version": 1,
            "id": self.device_id,
            "profile": self.selected,
            "active_profile": active,
            "rpm": rpm,
            "cpu_temperature": temperature,
            "start_pwm": pwm,
            "error": error,
            "settings": asdict(self.settings),
            "stress": {
                "running": bool(self.workers),
                "result": self.stress_result,
                "peak_temperature": self.stress_peak,
                "remaining": max(0, int(self.deadline - time.monotonic()))
                if self.workers
                else 0,
            },
        }

    def get_state(self):
        with self.lock:
            return self.state

    def action(self, action, values):
        with self.lock:
            self._tick()
            if action == "/v1/profile":
                profile = values.get("profile")
                if profile not in PROFILES:
                    raise ValueError("Unknown profile")
                if profile != "firmware" and self.state["error"]:
                    raise ValueError(self.state["error"])
                self.save(self.settings, profile)
                self.selected = profile
            elif action == "/v1/settings":
                settings = self.settings.update(values)
                self.save(settings, self.selected)
                self.settings = settings
            elif action == "/v1/stress/start":
                if self.workers:
                    raise ValueError("Stress test already running")
                if self.state["error"]:
                    raise ValueError(self.state["error"])
                temperature = self.state["cpu_temperature"]
                if temperature >= self.settings.stress_limit:
                    raise ValueError("CPU already at the configured temperature limit")
                count = min(self.settings.stress_workers, len(os.sched_getaffinity(0)))
                self.stress_peak = temperature
                self.deadline = time.monotonic() + self.settings.stress_seconds
                self.stress_result = "running"
                try:
                    for _ in range(count):
                        self.workers.append(
                            subprocess.Popen(
                                [
                                    sys.executable,
                                    "-c",
                                    CPU_WORKER,
                                    str(os.getpid()),
                                    str(self.settings.stress_seconds),
                                ],
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                            )
                        )
                except OSError:
                    self.stop_stress("could not start")
                    raise
            elif action == "/v1/stress/stop":
                if self.workers:
                    self.stop_stress("stopped by user")
            else:
                raise ValueError("Unknown operation")
            self._tick()
            return self.state

    def close(self):
        with self.lock:
            if self.workers:
                self.stop_stress("service stopped")
            self.restore()


class Api(HTTPServer):
    def __init__(self, address, controller, token):
        super().__init__(address, Handler)
        self.controller = controller
        self.token = f"Bearer {token}".encode()

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(3)
        return connection, address


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, value):
        body = json.dumps(value, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authenticated(self):
        value = self.headers.get("Authorization", "").encode()
        if hmac.compare_digest(value, self.server.token):
            return True
        self.send_json(401, {"error": "Unauthorized"})
        return False

    def do_GET(self):
        if self.authenticated():
            if self.path == "/v1/status":
                self.send_json(200, self.server.controller.get_state())
            else:
                self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        if not self.authenticated():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= MAX_REQUEST:
                raise ValueError("Invalid request length")
            values = json.loads(self.rfile.read(size)) if size else {}
            if not isinstance(values, dict):
                raise ValueError("Expected a JSON object")
            result = self.server.controller.action(self.path, values)
        except (ValueError, UnicodeError) as err:
            self.send_json(400, {"error": str(err)})
        except OSError as err:
            LOG.error("Operation failed: %s", err)
            self.send_json(503, {"error": "Host operation failed"})
        else:
            self.send_json(200, result)

    def log_message(self, fmt, *args):
        LOG.debug(fmt, *args)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sysfs", type=Path, default=Path("/sys"))
    parser.add_argument("--state-dir", type=Path, default=Path("/var/lib/blfan"))
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--channel", type=int, choices=range(1, 7), default=2)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    token = args.token_file.read_text().strip()
    if not re.fullmatch(r"[a-zA-Z0-9._~-]{32,128}", token):
        parser.error("Token must contain 32–128 URL-safe ASCII characters")
    args.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    with (args.state_dir / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(args, token, boot_id)


def run(args, token, boot_id):
    controller = Controller(Hardware(args.sysfs, args.channel), args.state_dir, boot_id)
    stop = threading.Event()

    def poll():
        while not stop.wait(1):
            controller.tick()

    worker = threading.Thread(target=poll, daemon=True)
    with Api((args.bind, args.port), controller, token) as server:
        server.timeout = 0.5
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        try:
            controller.tick()
            worker.start()
            LOG.info("Listening on %s:%s", args.bind, args.port)
            while not stop.is_set():
                server.handle_request()
        finally:
            stop.set()
            if worker.ident is not None:
                worker.join()
            controller.close()


if __name__ == "__main__":
    main()
