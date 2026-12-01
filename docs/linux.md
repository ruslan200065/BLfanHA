# Linux host setup

Run the backend on the machine with the physical fan. This guide assumes Debian or Ubuntu with systemd. The BLfanHA container can also run on this host using the Dockerfile and sysfs mount described in the [HAOS instructions](haos.md).

## Driver and firmware

Follow the [IT87 driver's build instructions](https://github.com/frankcrawford/it87) for your distribution and kernel. Prefer a DKMS install where the distribution supports it. An already working driver that exposes the same IT8613E hwmon attributes can also be used. Keep the firmware fan in automatic mode. With the driver loaded as root:

~~~sh
for h in /sys/class/hwmon/hwmon*; do
  [ "$(cat "$h/name")" = it8613 ] || continue
  cat "$h/fan2_input" "$h/pwm2_enable" "$h/pwm2_auto_start"
done
~~~

Expect positive RPM and `2` for automatic mode. `pwm2_auto_start` must be writable by the service. Some devices expose RPM but lack writable automatic PWM support. Validate the channel on hardware before configuring any raised profile.

## Install the native service

From the repository checkout:

~~~sh
sudo install -d -m 755 /opt/blfan
sudo install -d -m 700 /etc/blfan
sudo install -m 644 backend/blfand.py /opt/blfan/blfand.py
sudo install -m 644 backend/blfand.service /etc/systemd/system/blfand.service
sudo sh -c 'umask 077; test -s /etc/blfan/api.token || \
  tr -d "-" < /proc/sys/kernel/random/uuid > /etc/blfan/api.token'
sudo systemctl daemon-reload
sudo systemctl enable --now blfand.service
sudo systemctl status blfand.service
~~~

The host service uses the Python standard library. If your Linux installation is minimal, install Python 3.11 or newer and the `tzdata` package. The default listener is `127.0.0.1:8765`, suitable for HA on that host or a host-networked container.

If HA is on another machine or a bridged container, use `sudo systemctl edit blfand` to override `ExecStart`. Bind to the specific interface HA can reach and restrict inbound access to HA's address with a firewall. For connections across a network you do not trust, use a VPN or an HTTPS reverse proxy. Do not forward the port from the internet.

~~~ini
[Service]
ExecStart=
ExecStart=/usr/bin/python3 /opt/blfan/blfand.py --token-file /etc/blfan/api.token --bind 192.168.10.20 --channel 2
~~~

Replace the example address with the actual address and use only a verified channel. Restart with `sudo systemctl restart blfand`, then verify the backend URL with a local authenticated request.

~~~sh
token=$(sudo cat /etc/blfan/api.token)
curl -fsS -H "Authorization: Bearer $token" http://127.0.0.1:8765/v1/status
unset token
~~~

Adjust the URL if you changed the listener. Copy the token into Home Assistant's BLfanHA setup form. Continue with the [installation and profile instructions](../README.md#install).

To remove the backend, select **Firmware**, then run `sudo systemctl disable --now blfand`. The service restores the firmware setting when it stops. Its settings are in `/var/lib/blfan`, and its journal is available with `journalctl -u blfand`.
