#!/bin/sh
# Instala no sistema ou em uma raiz de empacotamento fornecida em DESTDIR.
set -eu
cd "$(dirname "$0")/.."
root=${DESTDIR:-}
prefix=${PREFIX:-/usr/local}
install -Dm755 bin/winlix "$root$prefix/bin/winlix"
for file in winlix.py recovery.py exchange.py iso_catalog.py updater.py autounattend.xml firstlogon.ps1 Winlix-Enable-SSH.ps1 Winlix-Enable-SSH.cmd Winlix-Enable-RDP.ps1 Winlix-Enable-RDP.cmd; do
    install -Dm644 "src/$file" "$root$prefix/lib/winlix/$file"
done
install -Dm755 src/rdp-askpass.sh "$root$prefix/lib/winlix/rdp-askpass.sh"
install -Dm644 protocol/winlix-image-v1.schema.json "$root$prefix/share/winlix/protocol/winlix-image-v1.schema.json"
install -Dm644 docs/ubuntu.md "$root$prefix/share/doc/winlix/ubuntu.md"
install -Dm644 docs/recovery.md "$root$prefix/share/doc/winlix/recovery.md"
install -Dm644 VERSION "$root$prefix/lib/winlix/VERSION"
install -Dm644 etc/winlix.toml "$root$prefix/lib/winlix/winlix.toml"
install -d "$root/etc/winlix/vms" "$root/etc/winlix/conf.d"
if [ ! -e "$root/etc/winlix/winlix.toml" ]; then
    install -m644 etc/winlix.toml "$root/etc/winlix/winlix.toml"
fi
install -Dm644 etc/70-winlix-clearpath.rules "$root/etc/udev/rules.d/70-winlix-clearpath.rules"
if [ -z "$root" ] && command -v udevadm >/dev/null; then
    udevadm control --reload
fi
