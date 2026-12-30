#!/bin/sh
# Builds the Debian package from a finished program: packaging/build.sh VERSION PROGRAM ARCHITECTURE [LICENCES]
# The architecture is arm64, armhf or amd64. Needs only dpkg-deb. The result is dist/my-sky-ARCHITECTURE.deb.
#
# With the architecture "all", PROGRAM is a folder with arm64/my-sky, armhf/my-sky and amd64/my-sky. The result is dist/my-sky.deb,
# which fits every computer. Versions in Python know only this name when they update.
set -eu
version=${1:?"Which version? Example: 1.0.0"}
program=${2:?"Which program?"}
architecture=${3:?"Which architecture? arm64, armhf, amd64 or all"}
echo "$version" | grep -Eqx '[0-9]+(\.[0-9]+)+' || { echo "Not a version number: $version"; exit 1; }

cd "$(dirname "$0")/.."

root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"

# One program does everything. The commands for setup and update are links to it.
if [ "$architecture" = all ]; then
    # postinst gives the right one its name.
    for one in arm64 armhf amd64; do install -D -m 755 "$program/$one/my-sky" "$root/usr/lib/my-sky/$one"; done
    mkdir "$root/usr/bin"
    file=my-sky.deb
else
    install -D -m 755 "$program" "$root/usr/bin/my-sky"
    file=my-sky-$architecture.deb
fi
ln -s my-sky "$root/usr/bin/my-sky-setup"
ln -s my-sky "$root/usr/bin/my-sky-update"
install -D -m 644 packaging/my-sky.service "$root/usr/lib/systemd/system/my-sky.service"
install -D -m 644 "${4:-LICENSE}" "$root/usr/share/doc/my-sky/copyright"

mkdir "$root/DEBIAN"
for name in preinst postinst prerm postrm; do
    install -m 755 "packaging/$name" "$root/DEBIAN/$name"
done
cat > "$root/DEBIAN/control" <<CONTROL
Package: my-sky
Version: $version
Architecture: $architecture
Maintainer: darshan64-bit <371379300+darshan64-bit@users.noreply.github.com>
Section: hamradio
Priority: optional
Depends: adduser, ca-certificates, tzdata
Installed-Size: $(du -sk "$root/usr" | cut -f1)
Homepage: https://github.com/darshan64-bit/my-sky
Description: Your own aircraft radar website
 Shows the aircraft that your antenna receives on a live map and in 3D, and
 keeps up to 30 days for replay. It needs a working decoder: Glint, readsb,
 dump1090-fa, ultrafeeder or adsb.im.
 .
 Free and open source, under the MIT licence.
CONTROL

mkdir -p dist
dpkg-deb --root-owner-group -Zxz --build "$root" "dist/$file"
