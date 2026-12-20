#!/bin/sh
# Builds the Debian package: packaging/build.sh 0.9.0
# Needs only dpkg-deb. The result is in the dist folder.
set -eu
version=${1:?"Which version? Example: packaging/build.sh 0.9.0"}
echo "$version" | grep -Eqx '[0-9]+(\.[0-9]+)+' || { echo "Not a version number: $version"; exit 1; }

cd "$(dirname "$0")/.."
python3 -B -c 'import originals, sys; sys.exit(" ".join(originals.changed_files()) or 0)'

root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
program=$root/usr/share/my-sky

# Exactly the files on the list of originals, and the list itself.
while read -r _ name; do
    install -D -m 644 "$name" "$program/$name"
done < files.sha256
install -m 644 files.sha256 "$program/files.sha256"

install -D -m 755 packaging/my-sky-setup "$root/usr/bin/my-sky-setup"
install -D -m 755 packaging/my-sky-update "$root/usr/bin/my-sky-update"
for name in my-sky-web my-sky-collector; do
    install -D -m 644 "packaging/$name.service" "$root/usr/lib/systemd/system/$name.service"
done
install -D -m 644 LICENSE "$root/usr/share/doc/my-sky/copyright"

mkdir "$root/DEBIAN"
for name in preinst postinst prerm postrm; do
    install -m 755 "packaging/$name" "$root/DEBIAN/$name"
done
cat > "$root/DEBIAN/control" <<CONTROL
Package: my-sky
Version: $version
Architecture: all
Maintainer: darshan64-bit <371379300+darshan64-bit@users.noreply.github.com>
Section: non-free/hamradio
Priority: optional
Depends: python3 (>= 3.9), python3-flask, python3-requests, adduser, ca-certificates, tzdata
Installed-Size: $(du -sk "$root/usr" | cut -f1)
Homepage: https://github.com/darshan64-bit/my-sky
Description: Your own aircraft radar website
 Shows the aircraft that your antenna receives on a live map and in 3D, and
 keeps the last 7 days for replay. It needs a working readsb.
 .
 Free for personal use at home. The licence does not allow changes.
CONTROL

mkdir -p dist
dpkg-deb --root-owner-group -Zxz --build "$root" "dist/my-sky_${version}_all.deb"
