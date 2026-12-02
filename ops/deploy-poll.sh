#!/usr/bin/env bash
set -Eeuo pipefail

repo=/opt/v2v
state_dir=/var/lib/v2v-deploy
marker="$state_dir/deployed.sha"

exec 9>/run/lock/v2v-production-deploy.lock
flock -n 9 || exit 0

if [[ ! -r "$marker" ]]; then
  echo "Missing deployment marker: $marker" >&2
  exit 1
fi

sha=$(runuser -u v2v -- git -C "$repo" ls-remote origin refs/tags/production | awk 'NR == 1 { print $1 }')
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Production tag is missing or invalid; leaving the current release running." >&2
  exit 0
fi

previous=$(cat "$marker")
if [[ "$sha" == "$previous" ]]; then
  exit 0
fi

checked_out=0
restore_previous_release() {
  local status=$?
  trap - EXIT
  if (( status != 0 )) && (( checked_out == 1 )); then
    echo "Deployment of $sha failed; restoring $previous." >&2
    runuser -u v2v -- git -C "$repo" reset --hard "$previous" || true
    systemctl restart v2v || true
  fi
  exit "$status"
}
trap restore_previous_release EXIT

runuser -u v2v -- git -C "$repo" fetch --force --depth=1 origin \
  refs/tags/production:refs/tags/production
fetched=$(runuser -u v2v -- git -C "$repo" rev-parse refs/tags/production)
if [[ "$fetched" != "$sha" ]]; then
  echo "Fetched production tag $fetched differs from advertised commit $sha." >&2
  exit 1
fi

runuser -u v2v -- git -C "$repo" reset --hard "$sha"
checked_out=1
runuser -u v2v -- /bin/bash "$repo/ops/deploy-application.sh"
systemctl restart v2v
systemctl is-active --quiet v2v

healthy=0
for attempt in $(seq 1 30); do
  if curl --fail --silent --show-error --max-time 3 \
    http://127.0.0.1:8000/health >/dev/null; then
    healthy=1
    break
  fi
  sleep 2
done

if (( healthy != 1 )); then
  echo "The application health endpoint did not recover after deployment." >&2
  exit 1
fi

printf '%s\n' "$sha" > "$marker.tmp"
chmod 0644 "$marker.tmp"
mv "$marker.tmp" "$marker"
checked_out=0
echo "Deployed $sha successfully."
