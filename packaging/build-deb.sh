#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
output=${1:-dist}
version=0.2.0
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/DEBIAN" "$output"
DESTDIR="$stage" PREFIX=/usr ./packaging/install.sh
cat > "$stage/DEBIAN/control" <<CONTROL
Package: winlix
Version: $version
Architecture: amd64
Maintainer: ShiftLeftPhietro <369164748+ShiftLeftPhietro@users.noreply.github.com>
Depends: python3 (>= 3.11), qemu-system-x86, qemu-system-gui, qemu-utils, genisoimage, curl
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
dpkg-deb --root-owner-group --build "$stage" "$output/winlix_${version}_amd64.deb"

profile="$stage/scania"
mkdir -p "$profile/DEBIAN"
install -Dm755 bin/winlix-scania "$profile/usr/bin/winlix-scania"
install -Dm644 etc/vms/scania-r560.toml "$profile/etc/winlix/vms/scania-r560.toml"
cat > "$profile/DEBIAN/control" <<CONTROL
Package: winlix-scania
Version: $version
Architecture: all
Maintainer: ShiftLeftPhietro <369164748+ShiftLeftPhietro@users.noreply.github.com>
Depends: winlix (>= $version)
Description: Perfil Winlix para o Teknic ClearPath MSP no Scania R560
CONTROL
printf '%s\n' /etc/winlix/vms/scania-r560.toml > "$profile/DEBIAN/conffiles"
find "$profile" -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group --build "$profile" "$output/winlix-scania_${version}_all.deb"
