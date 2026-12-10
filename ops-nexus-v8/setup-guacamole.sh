#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID == 0 ]] || exit 1
R=$(cd "$(dirname "$0")" && pwd)
D=/opt/nexus-v8-guacamole
install -d -m 700 "$D"
cd "$D"
[[ ! -e .env ]] || { echo 'Existing bastion; no overwrite';exit 1; }
install -m 600 "$R/guacamole.compose.yml" compose.yml
docker pull guacamole/guacamole:1.6.0
docker run --rm guacamole/guacamole:1.6.0 /opt/guacamole/bin/initdb.sh --postgresql > initdb.sql
test -s initdb.sql
# No public endpoint until default credentials are replaced.
printf 'GUAC_DB_PASSWORD=%s\n' "$(openssl rand -hex 32)" > .env
chmod 600 .env
# SQL schema is public, the DB container must be able to read it.
chmod 644 initdb.sql
docker compose -p nexus8-guac run --rm --no-deps --user 0:0 --entrypoint /bin/sh guacd -c 'chown 1001:1000 /recordings && chmod 2750 /recordings'
docker compose -p nexus8-guac up -d
printf 'Bastion bootstrap: use SSH tunnel 127.0.0.1:8780; change default credentials and configure allowed connections before enable.\n'
