#!/bin/bash
# Do the Linux packages work on the systems people have, with today's updates?
#
#   tools/try_linux_packages.sh dist                 on every system of the list, needs docker
#   tools/try_linux_packages.sh dist debian:13       on this one
#   tools/try_linux_packages.sh --inside dist        on this very system, as root, which has to be one to throw away
#
# The packages are built on Ubuntu 22.04. v2.9.4 passed every check there and ended on an updated Ubuntu 24.04 and
# 26.04 (docs/spikes/linux-network-helper.md, section 2): only a newer system shows that kind of fault.
#
# Each system is tried twice. An empty container shows whether the .deb asks for all that it needs. One that systemd
# runs, as a real computer, shows whether the helper starts, whom it lets in, and that it ends.
set -euo pipefail
unset "${!XDG_@}"     # GitHub names the settings folder of its own account, which the accounts here may not open

SYSTEMS=(ubuntu:22.04 ubuntu:24.04 ubuntu:26.04 debian:12 debian:13)

# A graphics driver and a window server that need no graphics card, and pgrep. They come after the .deb, which has to
# bring all that the app needs.
SCREEN="libgl1-mesa-dri libglx-mesa0 libegl-mesa0 xvfb xauth fonts-dejavu-core procps"

fail() { echo "FAILED: $*" >&2; exit 1; }

# As the account "someone", in a window server of its own.
as_someone() { runuser -u someone -- env HOME=/home/someone xvfb-run -a -s "-screen 0 1600x1000x24" "$@"; }
listens() { runuser -u someone -- env HOME=/home/someone netsentinel --smoke-listen 2>&1 || true; }

install_quietly() { apt-get install -y -qq "$@" > /dev/null; }

# The same package as an older version, with a file that the new one no longer has.
older_than() {
    local work=$1.older
    dpkg-deb -R "$1" "$work"
    sed -i 's/^Version: .*/Version: 0.0.1/' "$work/DEBIAN/control"
    touch "$work/usr/lib/netsentinel/_internal/only-in-the-old-version"
    dpkg-deb --root-owner-group -Znone -b "$work" "$1.older.deb" > /dev/null
    rm -r "$work"
}

# Not counted: what each user has recorded, the packages that are tried, the system's own logs, and the folder of a
# test run on the same machine (tests/conftest.py).
nothing_left() {
    local left
    left=$(find / -xdev -iname '*netsentinel*' -not -path '/home/*' -not -path '/root/*' -not -path '/proc/*' \
           -not -path "$(dirname "$1")*" -not -path '/var/tmp/try/*' -not -path '/var/log/*' \
           -not -path '/tmp/netsentinel-test-*' 2> /dev/null || true)
    [ -z "$left" ] || fail "left behind: $left"
    ! getent group netsentinel || fail "the group is still there"
}

try_deb() {
    echo "--- the .deb: an older version, then the update"
    mkdir -p /var/tmp/try
    cp "$1" /var/tmp/try/new.deb
    older_than /var/tmp/try/new.deb
    install_quietly /var/tmp/try/new.deb.older.deb
    install_quietly "$1"
    [ ! -e /usr/lib/netsentinel/_internal/only-in-the-old-version ] || fail "the update left a file of the old version"
    [ -z "$(dpkg -V netsentinel)" ] || fail "files differ from the package: $(dpkg -V netsentinel)"
    # shellcheck disable=SC2086    # a list of names
    install_quietly --no-install-recommends $SCREEN
    id someone > /dev/null 2>&1 || useradd --create-home someone

    echo "--- as a normal user, then as root (the web engine refuses root, and took the whole app with it)"
    as_someone netsentinel --smoke
    as_someone netsentinel --smoke-maps
    env HOME=/root xvfb-run -a -s "-screen 0 1600x1000x24" netsentinel --smoke-maps

    echo "--- removed, then removed with everything"
    apt-get remove -y -qq netsentinel > /dev/null
    ! command -v netsentinel || fail "it can still be started"
    apt-get purge -y -qq netsentinel > /dev/null
    [ -d /home/someone/.config/NetSentinel ] || fail "what the user has recorded is gone"
    rm -r /var/tmp/try
    nothing_left "$1"
}

try_service() {
    echo "--- the helper behind its socket"
    install_quietly "$1"
    command -v pgrep > /dev/null || install_quietly procps
    id someone > /dev/null 2>&1 || useradd --create-home someone
    systemctl is-enabled --quiet netsentinel-net.socket || fail "the socket would not come back after a restart"
    [[ $(listens) == *"FAILED: join_group"* ]] || fail "an account that is no administrator: $(listens)"
    usermod -aG netsentinel someone
    [[ $(listens) == *OK* ]] || { journalctl -u netsentinel-net.service --no-pager | tail -20 >&2; fail "$(listens)"; }
    ps -o user=,args= -C netsentinel-net
    ! pgrep -u root -x netsentinel-net || fail "the helper runs as root"
    systemctl is-failed netsentinel-net.service > /dev/null && fail "the service has failed"
    apt-get install -y -qq --reinstall "$1" > /dev/null
    [[ $(listens) == *OK* ]] || fail "after an update the helper does not answer: $(listens)"
    apt-get remove -y -qq netsentinel > /dev/null
    ! pgrep -x netsentinel-net || fail "the helper outlives the package"
    apt-get purge -y -qq netsentinel > /dev/null
    nothing_left "$1"
}

try_appimage() {
    local file=/home/someone/${1##*/} said
    echo "--- the AppImage, from an ordinary folder"
    install -m 755 -o someone "$1" "$file"
    # A container has no FUSE to mount the file with. Asked to, the file unpacks itself instead.
    if [ ! -r /dev/fuse ] || ! command -v fusermount3 > /dev/null; then
        export APPIMAGE_EXTRACT_AND_RUN=1
    fi
    as_someone "$file" --smoke
    as_someone "$file" --smoke-maps
    said=$("$file" --net-helper --stdio < /dev/null | head -1)
    [[ $said == *'"listens":true'* || $said == *'"listens": true'* ]] || fail "the helper in it says: $said"
    rm "$file"
}

one() { find "$folder" -maxdepth 1 -name "$1"; }

inside() {
    export DEBIAN_FRONTEND=noninteractive
    [ -n "${OFFLINE:-}" ] || apt-get update -qq
    if [ "$1" = --inside ]; then
        try_deb "$(one 'netsentinel_*_amd64.deb')"
        try_appimage "$(one 'NetSentinel-*-x86_64.AppImage')"
    fi
    if [ -d /run/systemd/system ]; then
        try_service "$(one 'netsentinel_*_amd64.deb')"
    elif [ "$1" = --service ]; then
        fail "systemd does not run here"
    fi
}

with_systemd() {
    local system=$1 box result=0
    # policy-rc.d is in the images only, and forbids every package to start its service.
    docker build -q -t try-netsentinel - > /dev/null << END
FROM $system
RUN apt-get update -qq && apt-get install -y -qq systemd systemd-sysv dbus && rm -f /usr/sbin/policy-rc.d
CMD ["/sbin/init"]
END
    box=$(docker run -d --privileged --cgroupns=private --tmpfs /run "${mounts[@]}" try-netsentinel)
    timeout 120 docker exec "$box" sh -c 'until [ -d /run/systemd/system ]; do sleep 1; done; systemctl is-system-running --wait' || true
    docker exec "$box" bash /try.sh --service /packages || result=1
    docker rm -f "$box" > /dev/null
    return $result
}

if [ "${1:-}" = --inside ] || [ "${1:-}" = --service ]; then
    folder=$(realpath "$2")
    inside "$1"
    exit
fi

folder=$(realpath "$1")
mounts=(-v "$folder:/packages:ro" -v "$(realpath "$0"):/try.sh:ro")
shift
[ $# -gt 0 ] || set -- "${SYSTEMS[@]}"
failed=()
for system in "$@"; do
    echo "=== $system"
    docker run --rm "${mounts[@]}" "$system" \
        bash -c 'apt-get update -qq && apt-get upgrade -y -qq > /dev/null && exec bash /try.sh --inside /packages' || failed+=("$system")
    with_systemd "$system" || failed+=("$system with systemd")
done
if [ ${#failed[@]} -gt 0 ]; then
    printf 'FAILED on: %s\n' "${failed[@]}" >&2
    exit 1
fi
echo "Works on: $*"
