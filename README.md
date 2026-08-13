<div align="center">

# 🎥 EM Decky Streamer

**Go live from your Steam Deck — straight to Twitch, YouTube, Kick, Facebook, or any RTMP server.**

Hardware-encoded streaming with per-platform keys, webcam picture-in-picture, on-screen
overlays, scene cards, and local recording — all from the Decky Quick Access menu.

*An [erganmedia](https://github.com/erganmedia) project.*

</div>

---

## ✨ Features

**Streaming**
- 🚀 **One-tap platform presets** — Twitch, YouTube, Kick, Facebook, or a custom RTMP/RTMPS URL
- ⚡ **Hardware H.264 encoding** (VAAPI) — low overhead while you game
- 🎚️ **Tunable video** — 1000–8000 kbps, resolution (Native / 720p / 800p / 1080p), 30 or 60 fps
- 🔊 **Tunable audio** — 96 / 128 / 160 / 192 / 256 kbps AAC
- 🛠️ **Advanced encoder options** — keyframe interval (GOP) and B-frames
- ⏱️ **Live duration indicator** and automatic recovery on network hiccups / sleep

**Stream keys**
- 🔑 **Per-platform keys** — each platform remembers its own key; switching platforms swaps it automatically
- 👁️ **Reveal toggle** — verify a long key instead of typing it blind
- 📄 **Import from file** — fill keys in Desktop Mode and import; a template is created for you on first run

**On-screen extras**
- 📷 **Webcam picture-in-picture** — drop a USB webcam into any corner (device / corner / size)
- 🅰️ **Text overlay** — title, social handle, or message (corner + size)
- ⏲️ **Timer overlay** — stream-elapsed timer or wall clock
- 🖼️ **Logo / watermark** — a PNG in any corner
- 🎬 **Scene cards** — flip to a full-screen *Be Right Back / Starting Soon / Ending / Custom* card **live**, without ending the stream

**Recording & audio**
- 💾 **Local recording** — save an MKV copy while streaming (reuses the stream's encode; survives an abrupt shutdown)
- 🎙️ **Microphone** with echo cancellation and **bundled** enhanced noise suppression

---

## 📸 Screenshot

![EM Decky Streamer](decky-streamer-screenshot.jpeg)

---

## 📦 Installation

> Installs as **“EM Decky Streamer”**, separate from any other streaming plugin — it won't overwrite them.

### From a release ZIP (easiest)

1. Get `em-decky-streamer.zip` (from releases, or build it — see below).
2. Copy it to your Steam Deck.
3. **Decky → ⚙️ Settings → General →** enable **Developer Mode**.
4. **Developer → Install Plugin from ZIP File →** pick the ZIP.
5. If it doesn't appear, reload Decky or reboot.

### Build it yourself

**Requirements:** Node 18+, pnpm, Docker (bundles GStreamer), and `jq`.

Fastest path — a self-contained ZIP with bundled GStreamer libraries:

```bash
make zip-full        # → tmp/em-decky-streamer.zip
```

Deploy over SSH while iterating (needs SSH enabled on the Deck):

```bash
make init            # scaffolds .env + installs deps
# edit .env: DECK_HOST=<deck-ip>, DECK_USER=deck, DECK_KEY=~/.ssh/id_rsa
make copy-ssh-key    # authorize your key on the Deck
make it              # build + deploy + restart Decky
```

| Command | What it does |
|---|---|
| `make zip` | Frontend-only ZIP (uses the Deck's system GStreamer) |
| `make zip-full` | ZIP **with bundled GStreamer** (recommended) |
| `make build` | Build frontend + backend libraries |
| `make it` | Build, rsync to the Deck, restart Decky |
| `make publish` | Build locally and upload to your Yolla bucket |
| `make install-deck-updater` | Install the on-device auto-updater on the Deck |
| `make uninstall-plugin` | Remove the plugin from the Deck |

### Publish + auto-update (build locally → Yolla bucket → Deck self-updates)

No CI needed: build on your machine (where Docker + GStreamer live), upload the artifact to
a **public [Yolla](https://github.com/erganmedia/yolla) bucket**, and let the Deck pull it.

```mermaid
flowchart LR
  dev["make publish (local build)"] --> bucket["Yolla public bucket<br/>zip + version.json"]
  bucket --> deck["Deck updater (timer)<br/>installs + restarts Decky"]
```

**One-time setup**

1. In the Yolla dashboard, create a **public** bucket (e.g. `em-decky-streamer`) and mint a
   **write-scoped** key. Note the public URL `https://em-decky-streamer.storage.<your-domain>`.
2. Fill the `YOLLA_*` values in `.env` (scaffolded by `make init`):
   ```
   YOLLA_API=https://yolla.<your-domain>
   YOLLA_BUCKET=em-decky-streamer
   YOLLA_KEY=<bucket key id>
   YOLLA_SECRET=<bucket key secret>
   YOLLA_PUBLIC_URL=https://em-decky-streamer.storage.<your-domain>
   ```
3. The published build **bakes in** the public URL (`YOLLA_PUBLIC_URL`), so the installed
   plugin knows where to pull updates from.

**Then updating is a button.** Open the plugin → **Updates** → **Check for Updates**, and if
one is available, **Update & Reload**. It downloads the latest zip from your bucket, swaps it
in, and reloads the plugin — no SSH, no reinstall. (If your Decky build can't hot-reload, it
asks you to restart Steam to finish.)

**Every release:** just `make publish`. The plugin picks it up the next time you tap *Check
for Updates*.

_Optional — fully hands-off:_ `make install-deck-updater` drops a systemd user timer that
checks the bucket ~2 min after boot and every 30 min and installs updates automatically.
For unattended restarts, add the passwordless-sudo rule the installer prints.

---

## 🎮 Usage

1. Open the **Decky** menu → **EM Decky Streamer**.
2. Pick a **Platform** and enter your **Stream Key**.
3. Set **Video Bitrate / Resolution / Framerate** and **Audio Bitrate**.
4. (Optional) Configure **Webcam**, **Overlays**, **Recording**, and **Scene Cards**.
5. Press **Start Streaming** 🔴.

**Recommended starting points:** 720p60 @ ~4500 kbps, or 1080p60 @ ~6000 kbps. Drop to
30 fps or 720p if your upload is limited.

### 🔑 Stream keys

Keys are stored **per platform**, so set up Twitch, YouTube, Kick, etc. once and switch
freely. Tap the key field and flip **Reveal key** to check what you entered.

**Import instead of typing.** On first run the plugin writes a template to
`~/homebrew/data/em-decky-streamer/stream_keys.json`. Fill it in from Desktop Mode
(real keyboard + clipboard), then tap **Import Keys From File**:

```json
{
  "twitch": "live_xxxxxxxx",
  "youtube": "xxxx-xxxx-xxxx-xxxx",
  "kick": "xxxxxxxx",
  "facebook": "FB-xxxxxxxx",
  "custom": "xxxxxxxx",
  "custom_rtmp_url": "rtmp://your.server/app"
}
```

Fill in only the platforms you use; blanks are ignored, `custom_rtmp_url` is optional, and
your edits are never overwritten.

### 📷 Webcam (picture-in-picture)

Plug the webcam in **before** starting, enable it, then choose the **device**
(or leave on *Auto*), **corner**, and **size**. Applies at stream start.

### 🅰️ Overlays

Enable any combination of **Text**, **Timer** (elapsed or wall clock), and **Logo**, each
with a corner. For the logo, drop a PNG at
`~/homebrew/data/em-decky-streamer/logo.png` in Desktop Mode. Overlays apply at stream start.

### 🎬 Scene cards

Switch to a full-screen **Be Right Back / Starting Soon / Ending / Custom** card — or back
to **Off (Live Gameplay)** — at any time. Toggling while live briefly restarts the pipeline,
so viewers see a short reconnect. Perfect for opening, intermissions, and outros.

### 💾 Recording

Toggle **Save recording while streaming** to keep a local **MKV** in
`~/Videos/em-decky-streamer/`. It reuses the stream's hardware encode (negligible extra
load) and MKV is used so the file stays valid even if the Deck shuts down unexpectedly.

### 🎙️ Microphone

Enable the mic for echo-cancelled voice. Enhanced noise suppression (rnnoise) is **bundled**
— no extra download needed. Adjust gain and, when available, the noise-reduction amount.

---

## 🌐 Platform RTMP URLs

Built-in presets:

| Platform | RTMP URL |
|---|---|
| Twitch | `rtmp://ingest.global-contribute.live-video.net/app` |
| YouTube | `rtmp://a.rtmp.youtube.com/live2` |
| Kick | `rtmp://fa723fc1b171.global-contribute.live-video.net/app` |
| Facebook | `rtmps://live-api-s.facebook.com:443/rtmp` |

For anything else, choose **Custom** and enter your server URL.

---

## 🩹 Troubleshooting

Logs live at `~/homebrew/logs/em-decky-streamer/`.

<details>
<summary><b>Stream won't start</b></summary>

- Double-check the stream key and that the platform's RTMP URL is reachable
- Confirm a stable connection
- Check the logs
</details>

<details>
<summary><b>Black screen / no video</b></summary>

- Restart the stream
- Check the logs for capture errors
</details>

<details>
<summary><b>Audio crackle / dropouts for a few seconds</b></summary>

Usually a transient stall — a Wi-Fi hiccup (most common), a slow SD card while recording, or
a brief GPU spike — that momentarily backs up the pipeline. The audio path is buffered and
decoupled to absorb short stalls, and the recording branch is drop-tolerant so a slow card
can't stall the live stream. If it persists:

- Prefer a strong 5 GHz Wi-Fi connection (or dock + Ethernet)
- Lower the video bitrate so the uplink has headroom
- If recording, use a fast microSD or record less often
- Check the logs around the timestamp for `rtmpsink` / `pulsesrc` warnings
</details>

<details>
<summary><b>Poor stream quality</b></summary>

- Lower the video bitrate, drop to 720p, or use 30 fps
- Close other network-heavy apps
</details>

<details>
<summary><b>Webcam not showing</b></summary>

- Plug it in **before** starting the stream
- Re-open the device dropdown to refresh, or leave it on *Auto*
- Some webcams expose several `/dev/video*` nodes — pick the one that previews correctly
- Overlays add some CPU load; if you see dropped frames, use a smaller size / 720p / 30 fps
</details>

<details>
<summary><b>Settings not saving</b></summary>

- Settings save on change; if in doubt, reload the plugin from Decky settings
</details>

---

## 📜 License

GPL-3.0-only.

## 🙏 Acknowledgments

- **[decky-streamer](https://github.com/deamos/decky-streamer)** by **Deamos** — the plugin EM Decky Streamer is built on
- **[decky-recorder-fork](https://github.com/SDH-Stewardship/decky-recorder-fork)** by marissa999 / safijari
- **[Recapture](https://git.sr.ht/~avery/recapture)** by Avery
- The **[Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader)** team
