# CI/CD

GitHub is the source of truth for the running application. Pushes to branches run the Python 3.12 compile check and test suite. Pull requests targeting main run the same checks. A push to main moves the production tag only after those checks pass.

The EC2 server polls that public tag once per minute. When it advances, the server fetches the tested commit, installs the project requirements, applies Alembic migrations, restarts the v2v service, and checks the health endpoint directly on localhost. If deployment or the health check fails, the poller restores the previous application commit and restarts the service. The production environment file, virtual environment, PostgreSQL data, and uploaded media stay on the server.

Check deployment activity with:
sudo journalctl -u v2v-deploy-poll.service

The root-owned poller must be installed from `ops/deploy-poll.sh` and the unit files in `ops/systemd/`. Install it once with `sudo install -o root -g root -m 0755 ops/deploy-poll.sh /usr/local/sbin/v2v-deploy-poll`, copy the service and timer to `/etc/systemd/system/`, then run `sudo systemctl daemon-reload && sudo systemctl enable --now v2v-deploy-poll.timer`. Initialize `/var/lib/v2v-deploy/deployed.sha` with the currently running commit before enabling the timer.

A failed CI run does not move the production tag, so the server keeps running the previous deployed commit. To roll back a successful but faulty deployment, revert the bad commit on main; after CI passes, the server deploys the reverted commit. Source changes must be committed and pushed to GitHub; the EC2 instance never writes to the repository.
