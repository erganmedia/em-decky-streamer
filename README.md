# EM Decky Streamer

A Decky Loader plugin for streaming Steam Deck gameplay to RTMP endpoints like Twitch, YouTube Live, Kick, and other streaming platforms.

Based on [decky-recorder-fork](https://github.com/SDH-Stewardship/decky-recorder-fork) by marissa999/safijari.

## Features

- **Platform Presets**: One-click setup for Twitch, YouTube, Kick, Facebook, or custom RTMP servers
- **Per-platform stream keys**: each platform stores its own key; switching platforms
  swaps the key automatically. Reveal toggle to verify entry, plus bulk import from a file
- **Hardware-accelerated H.264 encoding** using VAAPI for efficient streaming
- **Configurable video settings**:
  - Bitrate: 1000-8000 kbps
  - Resolution: Native (auto-detected), 720p, 800p, or 1080p
  - Framerate: 30 or 60 fps
- **Audio settings**:
  - Bitrate options: 96, 128, 160, 192, or 256 kbps
- **Advanced encoder options** (optional):
  - Keyframe interval (GOP size)
  - B-frames for improved compression
- **Webcam overlay (picture-in-picture)**: composite a plugged-in USB webcam into any
  corner of the stream, with selectable device, corner, and size
- **On-screen overlays**: custom text (title/handle/message), a live timer or wall clock,
  and a PNG logo/watermark — each with selectable corner
- **Scene cards**: switch to a full-screen "Be Right Back / Starting Soon / Ending" (or
  custom) card live, without ending the stream
- **Local recording**: save an MKV copy to disk while streaming (shares the stream's encode)
- **Microphone support** with echo cancellation
- **Optional enhanced noise cancellation** (requires additional binary)
- **Live stream duration indicator**

## Requirements

- Steam Deck with Decky Loader installed
- Node.js 18+ (for building from source)
- pnpm (for building from source)
- Docker (for building from source)
- jq (for building from source)

## Screenshot
![Decky-Streamer Example Screenshot](decky-streamer-screenshot.jpeg)

## Installation

### From Release ZIP

1. Download the latest `decky-streamer.zip` from releases
2. Open Decky Loader settings on your Steam Deck
3. Go to the "Developer" section
4. Click "Install Plugin From ZIP"
5. Select the downloaded ZIP file

### Building from Source

1. Initialize the project:
   ```bash
   make init
   ```

2. Edit the `.env` file with your Steam Deck's IP/hostname:
   ```
   DECK_USER=deck
   DECK_HOST=<your-steamdeck-ip>
   DECK_PORT=22
   DECK_HOME=/home/deck
   DECK_KEY=~/.ssh/id_rsa
   ```

3. Copy your SSH key to the Steam Deck:
   ```bash
   make copy-ssh-key
   ```

4. Build the plugin:
   ```bash
   make build
   ```

5. Deploy to your Steam Deck:
   ```bash
   make deploy
   ```

Or do it all in one step (after init):
```bash
make it
```

## Usage

1. Open the Decky menu on your Steam Deck

2. Find "Decky Streamer" in the plugin list

3. Configure your stream settings:
   - **Platform**: Select your streaming platform (Twitch, YouTube, etc.) or "Custom" for other RTMP servers
   - **Stream Key**: Your secret stream key from your platform's dashboard.
     Keys are stored **per platform**, so switching platforms shows that platform's
     own key. Tap the key field and toggle **Reveal key** to check what you typed.
   - **Video Bitrate**: Higher = better quality but more bandwidth
     - 4500 kbps recommended for 720p60
     - 6000 kbps recommended for 1080p60
   - **Resolution**: 720p recommended for stable streaming
   - **Framerate**: 60 fps for smooth gameplay, 30 fps for lower bandwidth
   - **Audio Bitrate**: 160 kbps is a good default

4. (Optional) Enable "Show Advanced Options" for:
   - **Keyframe Interval**: Controls how often full frames are sent (affects seeking/quality)
   - **B-Frames**: Improves compression quality but adds slight latency

5. (Optional) Under "Webcam Overlay", enable your webcam:
   - **Enable Webcam**: turns on the picture-in-picture overlay
   - **Device**: pick the capture device (or leave on "Auto" for the first detected)
   - **Position**: which corner the webcam appears in
   - **Size**: Small / Medium / Large (fraction of the stream width)
   - Webcam settings apply when you start the stream; stop the stream to change them.

6. Press "Start Streaming" to go live!

## Managing Stream Keys

Each platform keeps its own stream key, so you can set up Twitch, YouTube, Kick, etc.
once and switch between them without re-entering keys.

### Import keys from a file

Typing long keys on the virtual keyboard in Game Mode is painful. The plugin creates a
template file on first install so you can fill it in from Desktop Mode (real keyboard +
clipboard) and import it — no need to create the file yourself.

1. On first run the plugin writes `~/homebrew/data/em-decky-streamer/stream_keys.json`:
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
   Fill in only the platforms you use; leave the rest blank (blank values are ignored).
   `custom_rtmp_url` is optional. Your edits are never overwritten.
2. In the plugin, tap **Import Keys From File**.
3. Keys are merged into your per-platform storage and saved.

## Overlays, Recording & Scene Cards

### Overlays

In the **Overlays** section you can enable any combination of:

- **Text**: a title, social handle, or message; pick the corner and size.
- **Timer**: a stream-elapsed timer or a wall clock; pick the corner.
- **Logo**: a PNG watermark in a corner. Place your image at
  `~/homebrew/data/em-decky-streamer/logo.png` (copy it in Desktop Mode).

Overlays are applied when the stream starts, so set them before going live.

### Recording

Toggle **Recording → Save recording while streaming** to keep a local copy. The recording
is written as an MKV to `~/Videos/em-decky-streamer/` and reuses the stream's hardware
encode (negligible extra load). MKV is used so a recording survives an abrupt shutdown.

### Scene Cards

Use **Scene Cards** to switch to a full-screen card — **Be Right Back**, **Starting Soon**,
**Ending**, or **Custom Text** — without ending your stream. Selecting a card (or **Off**)
while live briefly restarts the pipeline, so viewers see a short reconnect. Great for
stepping away or opening/closing your stream.

## Platform RTMP URLs

The plugin includes built-in presets for these platforms:

| Platform | RTMP URL (built-in) |
|----------|---------------------|
| Twitch | `rtmp://ingest.global-contribute.live-video.net/app` |
| YouTube | `rtmp://a.rtmp.youtube.com/live2` |
| Kick | `rtmp://fa723fc1b171.global-contribute.live-video.net/app` |
| Facebook | `rtmps://live-api-s.facebook.com:443/rtmp` |

For custom RTMP servers, select "Custom" and enter your server URL.

## Enhanced Noise Cancellation (Optional)

For better microphone noise cancellation, you can download an enhanced binary:

```bash
# Download GPL-3 binary for superior denoising
denoise_version="1.03"
denoise_zip_url="https://github.com/werman/noise-suppression-for-voice/releases/download/v${denoise_version}/linux-rnnoise.zip"
denoise_zip_file_path="/home/deck/homebrew/data/decky-streamer/linux-rnnoise.zip"
denoise_extracted_file_path="/home/deck/homebrew/data/decky-streamer/librnnoise_ladspa.so"

mkdir -p /home/deck/homebrew/data/decky-streamer
wget "${denoise_zip_url}" -O "${denoise_zip_file_path}"
unzip -j "${denoise_zip_file_path}" 'linux-rnnoise/ladspa/librnnoise_ladspa.so' -d /tmp
mv /tmp/librnnoise_ladspa.so "${denoise_extracted_file_path}"
```

After installing, restart the microphone toggle to see noise reduction options.

## Troubleshooting

### Stream won't start
- Verify your stream key is correct
- Check that your platform's RTMP URL is accessible
- Ensure you have a stable internet connection
- Check the plugin logs at `~/homebrew/logs/decky-streamer/`

### Black screen / No video
- Try restarting the stream
- Check the plugin logs at `~/homebrew/logs/decky-streamer/`

### Poor stream quality
- Reduce video bitrate if your upload speed is limited
- Try 720p resolution instead of 1080p
- Use 30 fps instead of 60 fps to reduce bandwidth
- Close other network-intensive applications

### Audio issues
- Make sure game audio is playing through the default output
- If using microphone, try adjusting the gain
- Check that the correct microphone source is selected

### Webcam not showing
- Make sure the webcam is plugged in **before** starting the stream
- Re-open the device dropdown to refresh the list, or leave it on "Auto"
- Some webcams expose multiple `/dev/video*` nodes; pick the one that previews correctly
- The overlay adds CPU load — if you see dropped frames, use a smaller overlay size,
  drop to 720p, or stream at 30 fps

### Settings not saving
- Settings are saved when you change them
- If issues persist, try reloading the plugin from Decky settings

## License

GPL 3.0

## Acknowledgments

- [decky-recorder-fork](https://github.com/SDH-Stewardship/decky-recorder-fork) by marissa999/safijari
- [Recapture Plugin](https://git.sr.ht/~avery/recapture) by Avery
- [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) team
