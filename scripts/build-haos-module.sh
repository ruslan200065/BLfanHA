#!/usr/bin/env bash
# Build the pinned IT8613E module in a Debian or Ubuntu build environment.
set -euo pipefail

if [[ $# != 4 ]]; then
    echo "Usage: $0 <HAOS version/tag> <kernel release> <host .config> <output .ko>" >&2
    exit 2
fi
haos_tag=$1
release=$2
config=$(realpath "$3")
output=$(realpath -m "$4")
driver_commit=8fdc406fff148c033d7535a1ac3d905f77edf3cb

if [[ ! $haos_tag =~ ^[0-9]+\.[0-9]+(\.[a-z0-9]+)?$ || ! $release =~ ^6\.[0-9]+\.[0-9]+-haos$ ]]; then
    echo "Expected a HAOS tag such as 18.5.rc1 and a release such as 6.18.58-haos" >&2
    exit 2
fi
grep -qx 'CONFIG_X86_64=y' "$config"
grep -qx '# CONFIG_MODVERSIONS is not set' "$config"
grep -qx '# CONFIG_MODULE_SIG_FORCE is not set' "$config" || ! grep -q '^CONFIG_MODULE_SIG_FORCE=y' "$config"
grep -qx 'CONFIG_MODULES=y' "$config"

version=$release
version=$(printf '%s' "$version" | cut -d- -f1)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
cd "$scratch"

curl -fsSLo kernel.tar.xz "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-$version.tar.xz"
curl -fsSLo haos.tar.gz "https://codeload.github.com/home-assistant/operating-system/tar.gz/refs/tags/$haos_tag"
curl -fsSLo driver.tar.gz "https://codeload.github.com/frankcrawford/it87/tar.gz/$driver_commit"
tar -xJf kernel.tar.xz
tar -xzf haos.tar.gz
tar -xzf driver.tar.gz
haos=$scratch/operating-system-$haos_tag
driver=$scratch/it87-$driver_commit
expected=$(sed -n 's/^BR2_LINUX_KERNEL_CUSTOM_VERSION_VALUE="\([^"]*\)"$/\1/p' \
    "$haos/buildroot-external/configs/generic_x86_64_defconfig")
test "$expected" = "$version"

cd "linux-$version"
shopt -s nullglob
for source in "$haos"/buildroot-external/patches/linux/*.patch \
    "$haos"/buildroot-external/board/pc/generic-x86-64/patches/linux/*.patch; do
    patch --batch -p1 < "$source"
done
cp "$config" .config
jobs=$(nproc)
make -j"$jobs" olddefconfig
make -j"$jobs" LOCALVERSION= modules_prepare
test "$(cat include/config/kernel.release)" = "$release"

# modules_prepare does not build Module.symvers. This is only for hosts without
# MODVERSIONS. The kernel still checks vermagic, exported symbols and licensing.
make -j"$jobs" LOCALVERSION= M="$driver" KBUILD_MODPOST_WARN=1 \
    DRIVER_VERSION="$driver_commit" modules
mkdir -p "$(dirname "$output")"
cp "$driver/it87.ko" "$output"
modinfo -F vermagic "$output"
sha256sum "$output"
