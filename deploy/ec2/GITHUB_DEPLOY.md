# Deploying from GitHub (one button)

`.github/workflows/deploy-ec2.yml` builds and ships TRADΞOS to the EC2 server. Nobody's laptop is involved.

**What a run does:**
1. Runs the backend tests (a red build never ships).
2. Builds the Flutter web app for `https://tradeos.ndb.de5.net`.
3. Copies the build and `deploy/ec2/deploy_release.sh` to the server over SSH.
4. On the server, the script checks out the exact commit and rebuilds the containers; the API applies migrations on start. It then waits for the health check, and **rolls back to the previous commit if the API doesn't come up**. Finally it swaps in the new web app, refreshes admin static files and reloads Caddy.
5. Checks the public URL is healthy.

## One-time setup (about 5 minutes)

### 1. Make a dedicated deploy key
Use a new key, not the one used before. On any computer:

```bash
ssh-keygen -t ed25519 -f tradeos-github-deploy -N "" -C "github-actions-deploy"
```

This creates `tradeos-github-deploy` (private) and `tradeos-github-deploy.pub` (public).

### 2. Let the key in on the server
Add the **public** key to the server. If you can't SSH in, use the AWS console: EC2 → Instances → your instance → Connect → EC2 Instance Connect.

```bash
echo "<contents of tradeos-github-deploy.pub>" >> ~/.ssh/authorized_keys
```

While you're there, pin the server's host key for step 3:

```bash
ssh-keyscan -t ed25519 localhost | sed "s/^localhost/16.171.160.215/"
```

### 3. Add the GitHub secrets
In the repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Name | Value |
|---|---|
| `EC2_SSH_KEY` | the full contents of the **private** key file `tradeos-github-deploy` |
| `EC2_KNOWN_HOSTS` (recommended) | the line printed by the `ssh-keyscan` command in step 2 |

Then delete the private key file from your computer, or keep it in a password manager.

Optional repo **variables**, only if the defaults change: `EC2_HOST` (16.171.160.215), `EC2_USER` (ubuntu), `DEPLOY_DOMAIN` (tradeos.ndb.de5.net).

### 4. Open SSH to GitHub's runners
The EC2 **security group** must allow inbound port 22 from GitHub Actions. If SSH is limited to your home IP today, either:
- open port 22 to `0.0.0.0/0` (key-only login, no passwords), or
- use a self-hosted runner or GitHub's published IP ranges (`api.github.com/meta`, the `actions` list), which is large and changes often.

## Deploying
Go to **Actions → Deploy to EC2 → Run workflow**, choose the branch (default `test/integration`), and click Run. It takes about 6–12 minutes. The run summary shows the commit and the site link.

To require a second person's approval before each deploy, go to **Settings → Environments → production → Required reviewers**.

## Rolling back
Run the workflow again with an older branch or commit. If the API fails its health check, the script already rolls back on its own.
