#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
output=${1:-dist}
version=$(cat VERSION)
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/DEBIAN" "$output"
DESTDIR="$stage" PREFIX=/usr ./packaging/install.sh
cat > "$stage/DEBIAN/control" <<CONTROL
Package: winlix
Version: $version
Architecture: amd64
Maintainer: ShiftLeftPhietro <369164748+ShiftLeftPhietro@users.noreply.github.com>
Depends: python3 (>= 3.11), qemu-system-x86, qemu-system-gui, qemu-utils, virt-viewer, openssh-client, genisoimage, curl, grub-common, grub-pc-bin, grub-efi-amd64-bin, xorriso, mtools, busybox-static, cpio, kmod, zstd
Recommends: freerdp-x11, zenity
Description: Gestor de VMs Windows com passagem de USB para ClearPath
CONTROL
cat > "$stage/DEBIAN/conffiles" <<'CONFFILES'
/etc/winlix/winlix.toml
/etc/udev/rules.d/70-winlix-clearpath.rules
CONFFILES
find "$stage" -type d -exec chmod 755 {} +
cat > "$stage/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e
if [ "$1" = configure ] && command -v udevadm >/dev/null; then
    udevadm control --reload || true
fi
POSTINST
chmod 755 "$stage/DEBIAN/postinst"
package="$output/winlix_${version}_amd64.deb"
dpkg-deb --root-owner-group --build "$stage" "$package"
checksum=$(sha256sum "$package" | cut -d' ' -f1)
printf '{ "version": "%s", "sha256": "%s" }\n' "$version" "$checksum" > "$output/update.json"
