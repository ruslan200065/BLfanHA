# Home Assistant OS (generic x86-64)

This deployment uses a separate host Docker container and one external kernel module loaded over HAOS developer SSH. It is an advanced setup intended for self-managed HAOS systems. The Docker endpoint is bound to the host loopback address, and normal HAOS Core uses host networking. Do not publish the backend port to your LAN or the internet.

Tested hardware is the U59 Pro with IT8613E rev. 12. The module was verified on HAOS `18.5.rc1` with kernel `6.18.58-haos`. Other HAOS versions require a matching build and independent validation. The installer does not force the chip ID or override ACPI resource checks.

## 1. Build the matching driver

Enable [developer SSH](https://developers.home-assistant.io/docs/operating-system/debugging/) using a public key. SSH on port 22222 runs on the HAOS host. The Terminal & SSH app is a separate container. Use the actual address of your HAOS host in place of `ha.local`. Run these commands in Bash on a Debian/Ubuntu x86-64 build machine or WSL.

~~~bash
git clone https://github.com/ruslan200065/BLfanHA.git
cd BLfanHA
ssh -p 22222 root@ha.local 'uname -r; grep "^VERSION_ID=" /etc/os-release'
ssh -p 22222 root@ha.local 'zcat /proc/config.gz' > haos.config
sudo apt-get update
sudo apt-get install -y build-essential bc bison flex libelf-dev libssl-dev kmod \
  git curl xz-utils ca-certificates patch
bash scripts/build-haos-module.sh 18.5.rc1 6.18.58-haos haos.config out/it87.ko
~~~

Replace **both** version arguments with the values from your host. The helper uses that HAOS release's generic x86-64 kernel configuration metadata and patches, the live kernel config and a pinned revision of `frankcrawford/it87`. It supports the verified 6.x kernel build layout and requires module loading enabled, without MODVERSIONS or enforced signatures. You may need the compiler major version from `CONFIG_GCC_VERSION` in the downloaded config when building for another release.

Load only a module you built from trusted source. Loading an external module taints the running kernel and requires a rebuild when the kernel release changes. Unloading the module does not clear the diagnostic taint until reboot.

## 2. Load it and verify telemetry

~~~bash
ssh -p 22222 root@ha.local 'install -d -m 700 /mnt/data/blfan'
scp -O -P 22222 out/it87.ko root@ha.local:/mnt/data/blfan/
ssh -p 22222 root@ha.local
~~~

Run the following on the HAOS **host**.

~~~sh
module=/mnt/data/blfan/it87.ko
stock=/lib/modules/$(uname -r)/kernel/drivers/hwmon/coretemp.ko
test "$(modinfo -F vermagic "$module")" = "$(modinfo -F vermagic "$stock")" &&
  insmod "$module"
for h in /sys/class/hwmon/hwmon*; do
  [ "$(cat "$h/name")" = it8613 ] || continue
  cat "$h/fan2_input" "$h/pwm2_enable" "$h/pwm2_auto_start"
done
~~~

Expect positive RPM, `2` for automatic mode and a starting PWM from `0` to `255`. On this U59 Pro the channel is 2. For another board, start in firmware mode and independently verify the correct channel. If `insmod` fails, inspect `dmesg` for version, symbol or resource errors. Leave ACPI resource checks enabled.

## 3. Run the backend

On your build machine, from the checkout:

~~~bash
tar -czf - Dockerfile .dockerignore backend |
  ssh -p 22222 root@ha.local 'docker build -t blfan-backend:0.1.0 -'
~~~

On the HAOS host:

~~~sh
install -d -m 700 /mnt/data/blfan/state
umask 077
# Generate the token only once. Keep it private.
test -s /mnt/data/blfan/state/api.token ||
  tr -d '-' < /proc/sys/kernel/random/uuid > /mnt/data/blfan/state/api.token

docker run -d --name blfan-backend --restart unless-stopped \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  -p 127.0.0.1:8765:8765 \
  --mount type=bind,source=/sys,target=/host-sys \
  --mount type=bind,source=/mnt/data/blfan/state,target=/data \
  blfan-backend:0.1.0

token=$(cat /mnt/data/blfan/state/api.token)
curl -fsS -H "Authorization: Bearer $token" http://127.0.0.1:8765/v1/status
unset token
~~~

The container receives read/write access to the host's sysfs for PWM control. It does not get module loading capabilities, Docker's socket or a published LAN port. Review the backend source before running it.

In status, expect `"profile":"firmware"`, positive `rpm`, numeric `cpu_temperature` and `error:null`. Obtain the token from the local file and paste it into the integration's masked field. Continue with [HA installation and profile setup](../README.md#install).

## Reboot, update and remove

- The container restarts with Docker. **Driver loading is manual after a host reboot**. Run the verified `modinfo` / `insmod` step again from port 22222. Until then the backend reports missing hardware. Rebuild before loading after a kernel upgrade. A restart of HA Core alone does not unload the module.
- To update the backend, build the new Docker image, select **Firmware**, stop and remove the old container, and rerun the documented `docker run` with the new tag and the same state directory.
- To remove the service, select **Firmware**, then run `docker stop blfan-backend`, `docker rm blfan-backend` and `rmmod it87`. Stop the service before unloading the driver so it can restore the firmware setting. Keep the state directory if you intend to reinstall.
