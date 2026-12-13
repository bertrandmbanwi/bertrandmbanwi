#!/bin/bash
# Root-only, first-boot preparation under an outer eight-minute deadline.
# Only public code/package metadata enter cloud-init. Never add credentials here.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
umask 077
test "$(id -u)" = 0
. /etc/os-release
test "$ID" = ubuntu && test "$VERSION_ID" = 22.04

apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=15 update
apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=15 install -y --no-install-recommends \
  ca-certificates curl python3 git libkrb5-3 zlib1g liblttng-ust1 libssl3 libicu70

install -d -m 0750 -o root -g jitrunner /var/lib/jit-bootstrap
install -d -m 0700 -o jitrunner -g jitrunner /var/lib/jit-runner
package_url=$(python3 -c 'import json; print(json.load(open("/opt/jit/runner-package.json"))["url"])')
curl --proto '=https' --proto-redir '=https' --tlsv1.2 --location --max-redirs 3 \
  --fail --silent --show-error --max-time 180 --retry 2 --retry-max-time 180 \
  --output /var/lib/jit-bootstrap/runner.tar.gz "$package_url"
chown root:jitrunner /var/lib/jit-bootstrap/runner.tar.gz
chmod 0640 /var/lib/jit-bootstrap/runner.tar.gz
runuser -u jitrunner -- python3 /opt/jit/install_runner.py \
  --archive /var/lib/jit-bootstrap/runner.tar.gz --destination /var/lib/jit-runner/runner
rm -- /var/lib/jit-bootstrap/runner.tar.gz
systemctl daemon-reload
# Do not block cloud-final on a service ordered after cloud-final itself.
systemctl start --no-block jit-runner.service
