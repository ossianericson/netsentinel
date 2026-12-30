#!/bin/bash
# Does the snap work inside its sandbox, with the real snapd, base and graphics drivers?
#
#   sudo tools/try_snap.sh netsentinel_*_amd64.snap        on a whole Ubuntu that can be thrown away, never in a container
#
# A snap from a file gets two things by hand that the store gives by itself: its graphics drivers, and later on
# perhaps the one permission of the helper. What the user has to type, and what happens before, is tried here too.
set -euo pipefail
unset "${!XDG_@}"     # GitHub names the settings folder of its own account, which the accounts here may not open

fail() { echo "FAILED: $*" >&2; exit 1; }

file=$(realpath "$1")
cd /        # the folder of the build may be closed to the accounts below

# Two accounts with a login, as snapd wants it: an administrator, and one that is none.
for name in someone guest; do
    id "$name" > /dev/null 2>&1 || useradd --create-home "$name"
    loginctl enable-linger "$name"
done
usermod -aG sudo someone

as() {
    local name=$1 run
    shift
    run=/run/user/$(id -u "$name")
    for _ in $(seq 60); do [ ! -S "$run/bus" ] || break; sleep 1; done
    runuser -u "$name" -- env HOME="/home/$name" XDG_RUNTIME_DIR="$run" DBUS_SESSION_BUS_ADDRESS="unix:path=$run/bus" \
        QT_QPA_PLATFORM=offscreen "$@"
}
listens() { as "$1" /snap/bin/netsentinel --smoke-listen 2>&1 || true; }
expect() { local said; said=$(listens "$1"); [[ $said == *"$2"* ]] || fail "$1, $3: $said"; echo "    $1, $3: ${said##*$'\n'}"; }

echo "--- installed"
snap install --dangerous "$file"
snap connect netsentinel:gpu-2404 mesa-2404:gpu-2404
snap connections netsentinel
[ "$(snap connections netsentinel | awk '$2 == "netsentinel:network-control" { print $3 }')" = - ] ||
    fail "the permission of the helper is there before anybody gave it"

echo "--- before the one command"
as someone /snap/bin/netsentinel --smoke
as someone /snap/bin/netsentinel --smoke-maps
expect someone "FAILED: connect_snap" "before the command"

echo "--- after it"
snap connect netsentinel:network-control
expect someone "OK (through the helper)" "after the command"
ps -o user=,args= -C netsentinel-net
! pgrep -u root -x netsentinel-net || fail "the helper runs as root"
expect guest "FAILED: join_group" "no administrator"

echo "--- an update, which keeps the permission and what was recorded"
as someone sh -c 'echo mine > ~/snap/netsentinel/common/NetSentinel/mine'
snap install --dangerous "$file"
expect someone "OK (through the helper)" "after the update"
[ "$(cat /home/someone/snap/netsentinel/common/NetSentinel/mine)" = mine ] || fail "what the user has recorded is gone"

echo "--- removed"
snap remove --purge netsentinel
! pgrep -x netsentinel-net || fail "the helper outlives the snap"
left=$(find /var/snap /home/*/snap /etc/systemd/system -iname '*netsentinel*' 2> /dev/null || true)
[ -z "$left" ] || fail "left behind: $left"
echo "The snap works."
