# MeetFlow: install, build and publish guide

MeetFlow ships the way Utter does: a **Mac app you download from GitHub Releases** (`MeetFlow-macOS-arm64.dmg`),
a **website on GitHub Pages** with a download button and a live demo, and a README that links to both.

| You want to… | Section |
|---|---|
| Install and use MeetFlow on a Mac | [1. Install the Mac app](#1-install-the-mac-app) |
| Build the `.dmg` yourself | [2. Build the Mac app](#2-build-the-mac-app) |
| Publish: GitHub repo, website, releases with the `.dmg` | [3. Publish on GitHub](#3-publish-on-github) |
| *(Optional)* Windows, Linux or a shared server | [4. Optional: run on Windows, Linux or a server](#4-optional-run-on-windows-linux-or-a-server) |

```
 git tag v1.0.0 ──► Release workflow ──► GitHub Release
                     (GitHub Actions)     • MeetFlow-macOS-arm64.dmg  ◄── "Download for macOS" on the website/README
                                          • source zip, notes
                                          • (optional) Docker image for servers
 push to main ────► Website workflow ──► https://<you>.github.io/meetflow/
                                          • landing page · live demo (read-only) · download buttons
```

---

## 1. Install the Mac app

**Requirements:** macOS 13 or later, Apple silicon (M1 or newer), 16 GB RAM recommended, about 10 GB free disk,
and an internet connection for the first launch only.

1. Download **MeetFlow-macOS-arm64.dmg** from the website or the repository's **Releases** page.
2. Open it and drag **MeetFlow** onto **Applications**.
3. Open MeetFlow from Applications. The app isn't signed with a paid Apple developer certificate yet, so macOS
   asks you to confirm it once:
   1. On the warning, click **Done**.
   2. Open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next to MeetFlow.
   3. Confirm with your password.
4. The **setup assistant** appears. Wait about a minute for the first notification ("Preparing MeetFlow…"). It then:

   | Step | What it does | Size |
   |---|---|---|
   | 1. AI engine | Installs speech recognition, speaker detection and the MeetFlow server into MeetFlow's own folder | ~2 GB |
   | 2. Language model | Finds Ollama (or offers **Install Ollama for me**), then downloads the model | ~3.5 GB |
   | 3. Speech model | Downloads Whisper `large-v3-turbo` | ~1.5 GB |
   | 4. Speaker detection | *Optional.* Accept the model's conditions on Hugging Face and paste a free read token. You can do this later in **Settings** | small |

   Steps 1 and 2 run at the same time. On a typical home connection setup takes 10–30 minutes, once. If you quit
   halfway, it continues where it stopped next time.
5. Click **Open MeetFlow**. From then on it opens straight to the app, offline.

**Using it:**
- MeetFlow opens in its own window. It keeps your Mac awake while a recording is processing.
- Exports open a normal **Save** dialog.
- The **MeetFlow menu** has *Check for Updates…*, *Open Data Folder*, *Show Logs* and *Run Setup Assistant…*.
- Your data lives in `~/Library/Application Support/MeetFlow/data`.

**Updating:** download the new `.dmg` and replace the app in Applications. Your data and settings are kept. If
the new version needs different AI packages, the assistant updates them automatically and opens MeetFlow when done.

**Uninstalling:**
1. Drag MeetFlow from Applications to the Trash.
2. Delete `~/Library/Application Support/MeetFlow` (all recordings and transcripts are in there).
3. Optional: delete the downloaded models. The speech models are in `~/.cache/huggingface`. Remove the language
   model with `ollama rm qwen3.5:4b`, or uninstall Ollama.

**If something goes wrong:** MeetFlow menu → **Show Logs** (`launcher.log`, `meetflow.log`). See also
[5. Troubleshooting](#5-troubleshooting).

---

## 2. Build the Mac app

On an Apple-silicon Mac with Python 3 (any version that runs the build script):

```bash
cd meetflow
python3 packaging/macos/build_app.py --repo YOUR-USERNAME/meetflow
#   --verify   also does a clean test install of the AI engine and runs the test suite inside it (slower)
```

Output:
- `dist/MeetFlow.app`: try it straight away with `open dist/MeetFlow.app`.
- `dist/MeetFlow-macOS-arm64.dmg`: the file you publish (about 20 MB).

What the build does:
1. Downloads a pinned version of [uv](https://github.com/astral-sh/uv), a fast Python installer, and checks its
   checksum.
2. Resolves `requirements.txt` + `requirements-desktop.txt` into an exact **lock file** for macOS arm64, so every
   user installs the same tested package versions.
3. Assembles the app bundle:
   - the launcher, the icon and `uv`;
   - MeetFlow's code (`backend/ ai/ web/ desktop/ configs/ database/`).
4. Signs the app ad-hoc and creates the drag-to-Applications `.dmg`.

**Signing and notarizing (optional, removes the "Open Anyway" step).** With a paid Apple Developer account:
1. Install your *Developer ID Application* certificate in the Keychain.
2. Store notarization credentials once: `xcrun notarytool store-credentials meetflow …`.
3. Build with:

```bash
MEETFLOW_SIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" MEETFLOW_NOTARY_PROFILE=meetflow \
  python3 packaging/macos/build_app.py --repo YOUR-USERNAME/meetflow
```

*(These steps are wired into the build script but haven't been tested, because no Developer ID was available while
building.)*

---

## 3. Publish on GitHub

### 3.1 Create the repository and push

1. On github.com, click **+ → New repository**:
   - Name: `meetflow`.
   - Visibility: **Public**, like Utter. GitHub Pages is free only for public repositories.
   - Don't add a README; the project has its own. (If GitHub created one, `git pull origin main --allow-unrelated-histories` before the first push.)
2. In Terminal:

```bash
cd meetflow
python3 scripts/set_github_repo.py YOUR-USERNAME/meetflow   # puts your links into README and docs
git init -b main
git add .
git status            # check: no storage/, no .env, no build/ or dist/, no recordings except site/demo/media
git commit -m "MeetFlow 1.0.0"
git remote add origin https://github.com/YOUR-USERNAME/meetflow.git
git push -u origin main
```

> **Your data stays private.** Recordings, `.env`, the database, `build/` and `dist/` are excluded by `.gitignore`.
> The only audio in the repository is the synthetic demo sample.
>
> **Licence.** MeetFlow is MIT-licensed (`LICENSE`), like Utter.

### 3.2 Turn on the website

1. Go to **Settings → Pages → Build and deployment → Source**, and choose **GitHub Actions**.
2. Run **Actions → Website → Run workflow** once. After that it redeploys on every push that changes the site or
   the app.
3. Your site is live at **`https://YOUR-USERNAME.github.io/meetflow/`**:
   - **Download for macOS**: a direct link to the latest release's `.dmg`.
   - **/demo/**: the live, read-only MeetFlow app with a real sample meeting and interview.
   - Screenshots, measured results and FAQ, including the "Open Anyway" instructions.

Tick **Use your GitHub Pages website** under the repository's ⚙️ **About** to show the link in the sidebar. The
README already links to it in Utter's style (🌐 Website · ▶️ Live demo · ⬇️ Download).

### 3.3 Publish a release (this produces the `.dmg`)

```bash
git tag v1.0.0
git push origin v1.0.0
```

The **Release** workflow:
1. runs the tests,
2. creates the GitHub Release (source zip and notes),
3. builds **MeetFlow.app** on GitHub's Apple-silicon runner, test-installs its AI engine from scratch, runs the tests
   inside it, and attaches **MeetFlow-macOS-arm64.dmg**,
4. builds the optional Docker image for servers.

After about 15–25 minutes the website's **Download for macOS** button serves the new version. Links use
`/releases/latest/download/MeetFlow-macOS-arm64.dmg`, which always points to the newest release.

**Next versions:**
1. Set `VERSION` in `backend/version.py` (e.g. `1.0.1`).
2. Commit, tag `v1.0.1` and push.

The workflow stops if the tag and the version don't match. People on older versions see the update through
**MeetFlow → Check for Updates…**.

### 3.4 Refreshing the demo data (optional)

The demo shows `site/demo/demo-data.js` and `site/demo/media/`. To feature a different sample, process it in a
**copy** of a data folder, then run:

```bash
python3 scripts/build_site.py snapshot --storage /path/to/copy/of/data
python3 scripts/build_site.py build --repo YOUR-USERNAME/meetflow && python3 -m http.server -d _site 8080
```

Publish only recordings you have the right to share. The snapshot refuses to write if it finds local file paths.

### 3.5 Optional: a short URL like `utter-app.github.io`

Utter's site is the GitHub Pages site of an *organization* called `utter-app`. For example, to get
`https://meetflow-app.github.io/`:

1. **Create a free organization:** github.com → **+ → New organization → Free**, e.g. `meetflow-app`.
2. **Create the site repository** in it. The name must be exactly `meetflow-app.github.io`. Make it public, with a
   README.
3. **Create a deploy key** on your Mac:
   `ssh-keygen -t ed25519 -N "" -C "meetflow-site-deploy" -f meetflow_site_key`
4. In the **site** repository, add the key:
   - **Settings → Deploy keys → Add deploy key**: paste `meetflow_site_key.pub` and tick **Allow write access**.
   - **Settings → Pages → Source: Deploy from a branch → `main` / root**.
5. In your **code** repository, under **Settings → Secrets and variables → Actions**:
   - secret `PAGES_DEPLOY_KEY` = the contents of `meetflow_site_key`;
   - variable `PAGES_REPO` = `meetflow-app/meetflow-app.github.io`.
6. Run **Actions → Website → Run workflow**. Then point your links at the new address:
   `python3 scripts/set_github_repo.py YOUR-USERNAME/meetflow --site-url https://meetflow-app.github.io/`
   Commit and push. Delete the local key files.

*Own domain instead?* Add it under **Settings → Pages → Custom domain**, and set the repository variable
`SITE_URL` (e.g. `https://meetflow.example.org/`).

---

## 4. Optional: run on Windows, Linux or a server

Not needed for the Mac app. Use this to run MeetFlow on Windows (WSL2 + Docker Desktop) or Linux, or on a server
a team signs into from the browser. One container serves the same interface on port 8000.

```bash
git clone https://github.com/joffin225/meetflow.git && cd meetflow
cp .env.example .env          # set MI_UI_PASSWORD (required) and HF_TOKEN (speaker detection)
docker compose up -d --build  # or, with a released image: set MEETFLOW_IMAGE=ghcr.io/joffin225/meetflow:1.0.0
                              #   then: docker compose pull && docker compose up -d --no-build
```

Open `http://localhost:8000` (or `http://<server-ip>:8000`) and sign in with `MI_UI_PASSWORD`.

| Topic | How |
|---|---|
| NVIDIA GPU (much faster) | `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build` (needs the NVIDIA Container Toolkit) |
| HTTPS with your domain | DNS A record → server. In `.env`: `DOMAIN=…` and `MEETFLOW_PORT=127.0.0.1:8000`. Then `docker compose --profile https up -d` |
| PostgreSQL | Set `POSTGRES_PASSWORD` and `MI_DATABASE_URL=postgresql+psycopg://meetflow:<pw>@postgres:5432/meetflow`, then `docker compose --profile postgres up -d` |
| External AI API instead of Ollama | `MI_LLM_PROVIDER=openai_compatible`, `MI_LLM_BASE_URL`, `MI_LLM_MODEL`, `MI_LLM_API_KEY` **and** `MI_ALLOW_EXTERNAL_LLM=true`. Transcripts then leave the machine |
| Prebuilt image is private | On GitHub: your profile → **Packages → meetflow → Package settings** → change visibility to Public |
| Update | `git pull && docker compose up -d --build` (or bump `MEETFLOW_IMAGE` and `pull`) |
| Backup | `docker run --rm -v meetflow_data:/data -v "$PWD":/backup alpine tar czf /backup/meetflow-$(date +%F).tgz -C / data` |

Server sizing (check your provider's prices): 8+ vCPU and 32 GB RAM on CPU, or an NVIDIA GPU with 16 GB+ VRAM.
Ubuntu 24.04. In the firewall, open only 22, 80 and 443.

Before inviting a team:
- set a strong `MI_UI_PASSWORD`;
- turn on HTTPS;
- decide a retention policy (`MI_DELETE_MEDIA_AFTER_DAYS`);
- get everyone's consent to recording;
- schedule backups.

The shared password is a stop-gap: put SSO in front of MeetFlow before wide use.

---

## 5. Troubleshooting

| Symptom | Fix |
|---|---|
| "Apple could not verify MeetFlow…" | System Settings → Privacy & Security → **Open Anyway** (section 1, step 3) |
| Nothing visible for a minute on first launch | Normal: it's preparing Python (a notification says so). Check MeetFlow → Show Logs → `launcher.log` |
| "MeetFlow couldn't start" alert | Usually no internet on the first launch. Connect and open MeetFlow again |
| Setup step shows **Retry** | Click it. Downloads resume; check *Details* for the reason |
| Language model step: Ollama not starting | Open the Ollama app once yourself, then Retry |
| Warning: *Speaker diarization failed* | Settings → **Speaker detection**: accept the model conditions, paste a token, then re-process the recording |
| A processing step failed | Click **Retry from the failed step**. Finished steps are reused |
| Website: "Download for macOS" gives 404 | No release with a `.dmg` yet: tag a version (3.3) and wait for the Release workflow |
| Website workflow: "Pages not enabled" | Settings → Pages → Source: **GitHub Actions** |
| Release workflow: tag doesn't match | Set `VERSION` in `backend/version.py` to the tag without the `v` |
| Developers: run without packaging | `scripts/setup_mac.sh` once, then `scripts/run_local.sh` (browser at http://localhost:8000) |
