from datetime import datetime
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from backend.blfand import Api, Controller, Hardware, Settings


class SettingsTests(unittest.TestCase):
    def test_schedule_crosses_midnight(self):
        settings = Settings().update({"day_start": "22:00", "night_start": "06:00"})
        self.assertEqual(
            settings.active_profile("schedule", datetime(2026, 12, 1, 23)), "day"
        )
        self.assertEqual(
            settings.active_profile("schedule", datetime(2026, 12, 1, 6)), "night"
        )
        self.assertEqual(settings.active_profile("day"), "day")

    def test_rejects_invalid_values(self):
        for values in (
            {"day_pwm": -1},
            {"day_pwm": True},
            {"day_start": "24:00"},
            {"night_start": "08:00"},
            {"timezone": "missing/zone"},
            {"stress_seconds": 181},
            {"stress_limit": 91},
            {"unknown": 2},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                Settings().update(values)


class ControllerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.sysfs = root / "sys"
        hwmon = self.sysfs / "class" / "hwmon"
        hwmon.mkdir(parents=True)
        self.fan = (
            self.sysfs / "devices" / "platform" / "it87.2608" / "hwmon" / "hwmon3"
        )
        self.fan.mkdir(parents=True)
        (hwmon / "hwmon3").symlink_to(self.fan, target_is_directory=True)
        cpu = hwmon / "hwmon1"
        cpu.mkdir()
        (cpu / "name").write_text("coretemp")
        self.temperature = cpu / "temp1_input"
        self.temperature.write_text("48000")
        self.pwm = self.fan / "pwm2_auto_start"
        self.mode = self.fan / "pwm2_enable"
        self.rpm = self.fan / "fan2_input"
        for name, value in (
            ("name", "it8613"),
            ("pwm2_auto_start", "20"),
            ("pwm2_enable", "2"),
            ("fan2_input", "1400"),
        ):
            (self.fan / name).write_text(value)
        self.storage = root / "state"
        self.storage.mkdir()
        self.hardware = Hardware(self.sysfs, 2)
        self.controller = Controller(self.hardware, self.storage, "fake-boot")
        self.addCleanup(self.controller.close)
        self.controller.tick()

    def test_never_lowers_firmware_starting_pwm(self):
        state = self.controller.action("/v1/profile", {"profile": "night"})
        self.assertEqual(state["start_pwm"], 20)
        state = self.controller.action("/v1/profile", {"profile": "day"})
        self.assertEqual(state["start_pwm"], Settings().day_pwm)
        self.assertEqual(int(self.mode.read_text()), 2)
        state = self.controller.action("/v1/profile", {"profile": "firmware"})
        self.assertEqual(state["start_pwm"], 20)
        self.assertFalse(self.controller.override_path.exists())

    def test_lost_sensor_restores_firmware(self):
        self.controller.action("/v1/profile", {"profile": "day"})
        self.rpm.unlink()
        self.controller.tick()
        self.assertTrue(self.controller.get_state()["error"])
        self.assertEqual(int(self.pwm.read_text()), 20)
        self.assertFalse(self.controller.override_path.exists())

    def test_profiles_can_be_adjusted_independently(self):
        self.controller.action("/v1/profile", {"profile": "night"})
        settings = self.controller.action(
            "/v1/settings", {"night_pwm": 64, "day_pwm": 128, "night_start": "23:00"}
        )["settings"]
        self.assertEqual(settings["night_start"], "23:00")
        self.assertEqual(int(self.pwm.read_text()), 64)
        self.controller.action("/v1/profile", {"profile": "day"})
        self.assertEqual(int(self.pwm.read_text()), 128)
        self.controller.action("/v1/profile", {"profile": "firmware"})
        self.assertEqual(int(self.pwm.read_text()), 20)

    def test_recovers_abandoned_override_with_reenumerated_hwmon(self):
        self.controller.action("/v1/profile", {"profile": "day"})
        self.fan.rename(self.fan.with_name("hwmon4"))
        (self.sysfs / "class/hwmon/hwmon3").unlink()
        (self.sysfs / "class/hwmon/hwmon4").symlink_to(
            self.fan.with_name("hwmon4"), target_is_directory=True
        )
        self.pwm = self.fan.with_name("hwmon4") / "pwm2_auto_start"
        other = Controller(self.hardware, self.storage, "fake-boot")
        self.assertEqual(int(self.pwm.read_text()), 20)
        self.assertFalse(other.override_path.exists())
        self.assertEqual(other.selected, "day")

    def test_foreign_pwm_change_is_not_overwritten(self):
        self.controller.action("/v1/profile", {"profile": "day"})
        self.pwm.write_text("77")
        self.controller.tick()
        self.assertIn("externally", self.controller.get_state()["error"])
        self.assertEqual(int(self.pwm.read_text()), 77)
        self.pwm.write_text(str(Settings().day_pwm))
        self.controller.close()

    @patch("backend.blfand.subprocess.Popen")
    def test_stress_stops_at_temperature_limit(self, popen):
        popen.return_value.poll.return_value = None
        self.controller.action("/v1/stress/start", {})
        self.assertTrue(self.controller.get_state()["stress"]["running"])
        with self.assertRaisesRegex(ValueError, "already"):
            self.controller.action("/v1/stress/start", {})
        self.temperature.write_text("81000")
        self.controller.tick()
        result = self.controller.get_state()["stress"]
        self.assertFalse(result["running"])
        self.assertEqual(result["result"], "temperature limit")
        self.assertEqual(result["peak_temperature"], 81)
        self.assertEqual(int(self.pwm.read_text()), 20)
        popen.return_value.terminate.assert_called()

    @patch("backend.blfand.subprocess.Popen")
    def test_stress_stops_on_lost_temperature(self, popen):
        popen.return_value.poll.return_value = None
        self.controller.action("/v1/stress/start", {})
        self.temperature.unlink()
        self.controller.tick()
        self.assertEqual(
            self.controller.get_state()["stress"]["result"],
            "telemetry or fan control lost",
        )
        self.assertEqual(int(self.pwm.read_text()), 20)

    def test_http_authentication_and_profile(self):
        token = "x" * 32
        with Api(("127.0.0.1", 0), self.controller, token) as server:
            self.addCleanup(server.server_close)
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + "/v1/status", timeout=2)
                self.assertEqual(error.exception.code, 401)
                error.exception.close()
                with urlopen(
                    Request(
                        base + "/v1/profile",
                        data=b'{"profile":"day"}',
                        headers={"Authorization": f"Bearer {token}"},
                    ),
                    timeout=2,
                ) as response:
                    self.assertEqual(
                        json.load(response)["start_pwm"], Settings().day_pwm
                    )
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
