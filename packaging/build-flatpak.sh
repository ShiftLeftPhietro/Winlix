#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
output=${1:-dist}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$output"
# O frontend é um script POSIX. O runtime instalado é suficiente para exportá-lo.
app=io.github.ShiftLeftPhietro.winlix
flatpak build-init "$work/app" "$app" org.freedesktop.Platform org.freedesktop.Platform 25.08
install -Dm755 packaging/flatpak-launch "$work/app/files/bin/winlix"
flatpak build-finish --command=winlix --talk-name=org.freedesktop.Flatpak "$work/app"
flatpak build-export "$work/repo" "$work/app" stable
flatpak build-bundle "$work/repo" "$output/winlix.flatpak" "$app" stable \
    --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
