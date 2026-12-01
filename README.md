# BLfanHA

Control a Beelink fan from Home Assistant while retaining the controller's temperature curve. Read the tachometer and CPU temperature, switch between day and night, or run a short CPU load test.

[Инструкция на русском](docs/ru.md) · [Home Assistant OS setup](docs/haos.md) · [Linux setup](docs/linux.md)

## Compatibility

| Platform | Status |
| --- | --- |
| Beelink U59 Pro, IT8613E revision 12, HAOS generic x86-64 | Verified on HAOS 18.5.rc1, kernel 6.18.58-haos. Fan channel 2 responded to automatic starting PWM changes, about 1160 to 3000 RPM at 42 °C. |
| Beelink ME mini / Mini S12 with IT8613E | Candidate. Independent reports show fan control with the same driver. BLfanHA has not been hardware-tested on these models. Confirm the tachometer, writable automatic start setting and PWM channel before use. |
| Debian/Ubuntu and other Linux distributions | The host service requires Python 3.11+, an IT8613E-compatible driver with sysfs control, and a readable CPU temperature from coretemp or k10temp. See the [native Linux instructions](docs/linux.md). |
| Home Assistant Container or a VM | Run the backend on the **physical Linux host** that owns the fan. HA only needs HTTP(S) access to the backend. A guest without hardware access cannot control the host fan. |
| Windows, macOS, Raspberry Pi GPIO and other fan controllers | Unsupported by this backend. |

The HA integration has a declared minimum of **Home Assistant 2025.10**. The kernel module is built for **the running host kernel** and is installed separately. A HACS or Marketplace download installs only the Home Assistant integration.

## Install

1. Set up the backend using the [HAOS instructions](docs/haos.md) or [Linux instructions](docs/linux.md). Verify the backend reports positive RPM and a CPU temperature in Firmware mode.
2. On HA **2026.11 or later**, open **Settings → Marketplace → Custom repositories**. On older HA with HACS, open **HACS → Custom repositories**. Add this repository as an **Integration** and download BLfanHA.
3. Restart Home Assistant. Open **Settings → Devices & services → Add integration → BLfanHA**. Enter the backend URL and the API token. For the documented HAOS deployment the URL is `http://127.0.0.1:8765`.
4. On the BLfanHA device, set **Day starting PWM**, **Night starting PWM**, **Day starts**, and **Night starts**. Choose **Schedule** on the **Fan profile** entity to activate time-based switching. The backend takes its time zone from Home Assistant when you select Schedule or change a start time. **Configure** lets you change both boundaries together and tune the stress test.

[Add BLfanHA through My Home Assistant](https://my.home-assistant.io/redirect/hacs_repository/?owner=ruslan200065&repository=BLfanHA&category=integration) · [About Marketplace](https://www.home-assistant.io/integrations/marketplace/)

For a manual installation, copy `custom_components/blfan` from this repository into your HA configuration directory under `custom_components`, then restart HA and add the integration.

## Profiles and measurements

| Setting | Default | Behavior |
| --- | ---: | --- |
| Startup profile on a fresh install | Firmware | Uses the fan controller's original value |
| Day and night start | 08:00 and 22:00 | Schedule follows the selected time zone and supports crossing midnight |
| Day starting PWM | 40% | Independent slider. Adjust by observing actual RPM |
| Night starting PWM | 0% | Uses the factory curve until you set a higher floor |
| CPU test | 30 s, 2 workers, 80 °C | Configurable for 5–180 s, 1–16 workers and 60–90 °C. Worker count is capped by available CPUs |

**Starting PWM is a parameter of the hardware's automatic curve.** The sliders use 0–100% of the controller's 0–255 range. RPM is measured independently. BLfanHA changes the starting PWM while automatic control is active, with the original firmware value as the floor. **Firmware** always restores the original curve. Set either profile to **0%** to use the factory curve in that profile. Do not run another fan controller against the same channel.

The host owns the schedule and continues enforcing it when HA is offline. The selected profile is saved. The stress test starts only when you press the button, requires a valid temperature and positive RPM, and temporarily uses at least the day starting PWM. It ends on timeout, temperature limit, missing telemetry, manual stop or backend shutdown. On completion the backend resumes the selected profile. It is a cooling comparison tool and does not diagnose hardware stability. HA shows test state, remaining time and peak sampled CPU temperature.

A clean service stop restores the initial PWM. If the process is killed, its saved override lets the backend recover on restart. If the kernel module disappears or the cooling device changes, restoration may have to wait until the original device is available. If another program changed PWM, the backend reports the conflict instead of overwriting it.

## Troubleshooting

- **No RPM or controller unavailable:** check `uname -r`, `lsmod` and the hwmon names. Device indices can change at boot. Search for `it8613` rather than assuming `hwmon3`.
- **RPM is zero or the wrong channel responds:** verify the physical channel and change `--channel` only after measuring it. Channel 2 is the verified mapping on the tested U59 Pro.
- **Automatic mode required:** leave hardware fan control set to Auto in UEFI. The backend expects `pwmN_enable=2`.
- **Temperature missing:** verify `coretemp` or `k10temp` exposes valid readings. A valid temperature and RPM are required before the backend raises PWM or starts a test.
- **HA reports a connection error:** try the authenticated status request from the host, verify the URL is reachable from HA and check the token.
- **After a HAOS update or reboot:** see the [driver reload and rebuild instructions](docs/haos.md). The service can be reached even with no driver, but reports a controller fault until the module is loaded.

## Development

On Linux, run `python3 -m unittest discover -s tests -v`. Tests use synthetic sysfs data and a loopback HTTP server. The integration and backend are MIT licensed. The separately built module remains under its upstream GPL license. No module binaries are distributed here.

[Driver source](https://github.com/frankcrawford/it87) · [HAOS IT8613E discussion](https://github.com/home-assistant/operating-system/issues/4869)
