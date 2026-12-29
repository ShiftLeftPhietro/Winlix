#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
output=${1:-dist}
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/DEBIAN" "$output"
DESTDIR="$stage" PREFIX=/usr ./packaging/install.sh
cat > "$stage/DEBIAN/control" <<'CONTROL'
Package: winlix
Version: 0.1.0
Architecture: amd64
Maintainer: ShiftLeftPhietro <369164748+ShiftLeftPhietro@users.noreply.github.com>
Depends: python3 (>= 3.11), qemu-system-x86, qemu-system-gui, qemu-utils, genisoimage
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
dpkg-deb --root-owner-group --build "$stage" "$output/winlix_0.1.0_amd64.deb"
