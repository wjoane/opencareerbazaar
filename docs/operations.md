# Operations

How to set up a server and keep it running. The design and its reasons are in the
[CI/CD specification](specs/M35-ci-cd.md).

## 1. Set up the test server

Do this once. The server is an OVHcloud VPS with Ubuntu. Its administrator is the user
`ubuntu`, because `root` cannot log in. Commands on the server need a root shell, unless
stated otherwise: log in with `ssh ubuntu@SERVER`, then run `sudo -i`.

### 1.1 Server and DNS

1. Order an [OVHcloud VPS-2](https://www.ovhcloud.com/en-ie/vps/) (8 GB RAM, 75 GB disk) in
   an EU location, with the current Ubuntu LTS and no extra software.
2. Log in with the user and temporary password from the delivery email. The server asks for
   a new password and then closes the connection.
3. On **your computer**, run `ssh-copy-id ubuntu@SERVER`. Then check that
   `ssh ubuntu@SERVER` no longer asks for the password of the server. §1.2 switches password
   login off.
4. Choose the address of the site, such as `test.opencareerbazaar.org` or a subdomain of
   another domain that you own. Create a DNS `A` record for it with the IPv4 address of the
   server. Add an `AAAA` record only if `curl -6 https://ifconfig.co` works on the server.
5. In the OVHcloud Control Panel, open the **Automated backup** tab of the VPS and check that
   the included backup is on. It restores the whole server, not single records.

### 1.2 Base system

```bash
apt update && apt full-upgrade -y
apt install -y age git ufw unattended-upgrades ca-certificates curl
dpkg-reconfigure -f noninteractive unattended-upgrades

printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' \
  > /etc/ssh/sshd_config.d/00-keys-only.conf
systemctl reload ssh

ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
```

Keep this session open and check in a second terminal that you can still log in.

Install Docker from its own repository ([Debian](https://docs.docker.com/engine/install/debian/),
[Ubuntu](https://docs.docker.com/engine/install/ubuntu/)), including the Compose plugin.
Compose must be 2.24 or newer. Then limit the container logs:

```bash
cat > /etc/docker/daemon.json <<'JSON'
{ "log-driver": "local", "log-opts": { "max-size": "20m", "max-file": "5" } }
JSON
systemctl restart docker
```

Docker opens published ports past `ufw`. This is safe here because
`docker-compose.server.yml` publishes only ports 80 and 443 to the outside.

### 1.3 Deploy user

```bash
adduser --disabled-password --gecos '' deploy
usermod -aG docker deploy
install -d -o deploy -g deploy -m 750 /opt/opencareerbazaar /opt/opencareerbazaar/config

# A folder in memory for the decrypted settings during a deployment
echo 'd /run/opencareerbazaar 0700 deploy deploy -' > /etc/tmpfiles.d/opencareerbazaar.conf
systemd-tmpfiles --create

curl -fsSL https://raw.githubusercontent.com/wjoane/opencareerbazaar/main/infra/deploy/ocb-deploy \
  -o /usr/local/bin/ocb-deploy
chmod 755 /usr/local/bin/ocb-deploy
```

Read the downloaded file before using it. Deployments never change it: when
`infra/deploy/ocb-deploy` changes, repeat the last two commands.

On **your computer**, create the key for GitHub:

```bash
ssh-keygen -t ed25519 -N "" -C "github-deploy-test" -f ~/ocb-deploy-test
```

On the server, allow this key to start deployments and nothing else:

```bash
install -d -o deploy -g deploy -m 700 /home/deploy/.ssh
echo 'restrict,command="/usr/local/bin/ocb-deploy" PASTE-THE-PUBLIC-KEY' \
  > /home/deploy/.ssh/authorized_keys
chown deploy:deploy /home/deploy/.ssh/authorized_keys
chmod 600 /home/deploy/.ssh/authorized_keys
```

### 1.4 Settings and secrets

On **your computer**, in the repository:

```bash
umask 077 && mkdir -p ~/ocb-test && age-keygen -o ~/ocb-test/age.key
cp infra/deploy/server.env.example ~/ocb-test/server.env
cp infra/deploy/secrets.example ~/ocb-test/secrets.env
```

1. Store `age.key` in your password manager. Without it, all secrets must be created again.
2. In `server.env`, set `SITE_ADDRESS` to the address of the site, and
   `CORS_ALLOWED_ORIGINS` to the same address with `https://` in front.
3. Fill in `secrets.env`. Create each password with `openssl rand -hex 24`. Use AI provider
   keys that are different from your development keys. The password hash needs single quotes.
4. In `config/portals.yml`, check that each `user_agent` links to a page that exists, so
   that job sites can see who collects from them.
5. Encrypt the secrets and copy the files:

```bash
age -r "$(age-keygen -y ~/ocb-test/age.key)" -o ~/ocb-test/.secrets ~/ocb-test/secrets.env
scp ~/ocb-test/.secrets ~/ocb-test/server.env config/portals.yml \
  ubuntu@SERVER:
ssh -t ubuntu@SERVER 'sudo install -o deploy -g deploy -m 600 .secrets server.env portals.yml \
  /opt/opencareerbazaar/config/ && rm .secrets server.env portals.yml'
shred -u ~/ocb-test/secrets.env
```

Switch off the scheduler on your own computer while the test server collects from the
same portals, so that the job sites do not get double the requests.

### 1.5 GitHub

In the repository settings:

1. **Environments → New environment** `test`. Limit it to the branch `main`.
2. Environment secrets: `DEPLOY_SSH_KEY` (content of `~/ocb-deploy-test`) and
   `SECRETS_AGE_KEY` (the line of `age.key` that starts with `AGE-SECRET-KEY-`).
3. Environment variables: `SITE_ADDRESS` (as in `server.env`), `DEPLOY_HOST` (address of the
   server) and `DEPLOY_KNOWN_HOSTS`
   (output of `ssh-keyscan -t ed25519 SERVER`). Compare its fingerprint with the output of
   `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the server.
4. After the first run of the **Deploy** workflow, open each of the three packages under
   your profile and set its visibility to **Public**, so that the server can download them.
5. **Secrets and variables → Actions → Variables**: set `TEST_SERVER_READY` to `true`.
   Before that, the workflow publishes images but does not deploy.

Then delete `~/ocb-deploy-test` and `~/ocb-test/age.key` from your computer. Start the
first deployment with **Actions → Deploy → Re-run all jobs**.

### 1.6 First use

Create an account on the site, then make it an administrator:

```bash
docker exec opencareerbazaar-api-1 python -m app.scripts.manage_users promote YOUR@EMAIL
```

## 2. Everyday tasks

| Task | How |
|---|---|
| Deploy | Merge a pull request |
| Undo a change | Revert it in a new pull request. Older versions cannot be deployed |
| See why a deployment failed | `/opt/opencareerbazaar/logs/deploy/`, newest file |
| See application logs | `/opt/opencareerbazaar/logs/<component>/` |
| See container logs | `docker logs opencareerbazaar-<service>-1` |
| Change the portals | Edit `config/portals.yml` on the server, then `docker restart opencareerbazaar-worker-1 opencareerbazaar-scraper-worker-1 opencareerbazaar-scheduler-1` |
| Change a setting | Edit `config/server.env`, then re-run the last **Deploy** workflow |
| Change a secret | Decrypt, edit, encrypt and copy `.secrets` as in §1.4, then re-run the last **Deploy** workflow |
| Open MinIO, LiteLLM or MLflow | `ssh -L 9001:localhost:9001 ubuntu@SERVER`, then <http://localhost:9001>. LiteLLM uses port 4000, MLflow 5000 |
| Check disk space | `df -h /` and `docker system df` |

The Postgres passwords are stored in the database when it is created. To change one, also
run `ALTER USER ... PASSWORD ...` in the `postgres` container, directly before the deployment.

## 3. When a deployment fails

The workflow output says which case it is:

| Message | Meaning | What to do |
|---|---|---|
| `The site was not changed` | Settings, download or disk space | Fix the cause, re-run |
| `The previous version is running again` | The new version failed and was rolled back | Read the log, fix it in a pull request |
| `FAILED after reopening` | The site works, but a worker does not | Check `docker ps` and the worker logs |
| `GOING BACK FAILED TOO` | The maintenance page is on, nobody can use the site | See below |
| `This was the first deployment` | There is no older version | Fix the cause, re-run |

### When going back failed too

First look for `Updating the database` in the workflow output:

- **It is not there:** the databases were not changed. Do not restore them: the dumps can be
  incomplete, and restoring one would damage a good database. Fix the cause and re-run the
  workflow of the version in `/opt/opencareerbazaar/current`.
- **It is there:** restore the databases by hand as described here.

Stop the application containers, because a database in use cannot be replaced. The dump
folder is named in the message. For each of its three files:

```bash
docker exec -i opencareerbazaar-postgres-1 sh -c \
  'pg_restore -U "$POSTGRES_USER" --clean --if-exists --create --exit-on-error -d postgres' \
  < /opt/opencareerbazaar/dumps/FOLDER/POSTGRES_DB.dump
```

Then re-run the workflow of the version in `/opt/opencareerbazaar/current`. Only if the site
must open before that, remove `/opt/opencareerbazaar/caddy/maintenance.on`.

Dumps stay on the same server. They protect against a failed deployment, not against the
loss of the server; real backups are planned in M40.
