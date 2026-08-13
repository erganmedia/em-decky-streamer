import {
  ButtonItem,
  definePlugin,
  PanelSection,
  PanelSectionRow,
  ServerAPI,
  staticClasses,
  Dropdown,
  DropdownOption,
  SingleDropdownOption,
  Router,
  ToggleField,
  SliderField,
  TextField,
  showModal,
  ConfirmModal
} from "decky-frontend-lib";

import {
  VFC,
  useState,
  useEffect
} from "react";

import { FaBroadcastTower } from "react-icons/fa";

// Streaming platform presets
const STREAMING_PLATFORMS = {
  twitch: { name: "Twitch", url: "rtmp://ingest.global-contribute.live-video.net/app" },
  youtube: { name: "YouTube", url: "rtmp://a.rtmp.youtube.com/live2" },
  kick: { name: "Kick", url: "rtmp://fa723fc1b171.global-contribute.live-video.net/app" },
  facebook: { name: "Facebook", url: "rtmps://live-api-s.facebook.com:443/rtmp" },
  custom: { name: "Custom", url: "" }
};

// Platform dropdown options (defined outside component for stable reference)
const PLATFORM_OPTIONS: DropdownOption[] = Object.entries(STREAMING_PLATFORMS).map(([key, value]) => ({
  data: key,
  label: value.name
} as SingleDropdownOption));

// Base resolution options (native will be added dynamically with detected resolution)
const BASE_RESOLUTION_OPTIONS: DropdownOption[] = [
  { data: "native", label: "Native (Display)" } as SingleDropdownOption,
  { data: "720p", label: "720p (1280x720)" } as SingleDropdownOption,
  { data: "800p", label: "800p (1280x800)" } as SingleDropdownOption,
  { data: "1080p", label: "1080p (1920x1080)" } as SingleDropdownOption
];

// Audio bitrate options (defined outside component for stable reference)
const AUDIO_BITRATE_OPTIONS: DropdownOption[] = [
  { data: 96, label: "96 kbps" } as SingleDropdownOption,
  { data: 128, label: "128 kbps" } as SingleDropdownOption,
  { data: 160, label: "160 kbps" } as SingleDropdownOption,
  { data: 192, label: "192 kbps" } as SingleDropdownOption,
  { data: 256, label: "256 kbps" } as SingleDropdownOption
];

// Framerate options
const FRAMERATE_OPTIONS: DropdownOption[] = [
  { data: 30, label: "30 fps" } as SingleDropdownOption,
  { data: 60, label: "60 fps" } as SingleDropdownOption
];

// Keyframe interval options (0 = encoder default)
const KEYFRAME_INTERVAL_OPTIONS: DropdownOption[] = [
  { data: 0, label: "Default" } as SingleDropdownOption,
  { data: 30, label: "30 (1s @ 30fps)" } as SingleDropdownOption,
  { data: 60, label: "60 (2s @ 30fps)" } as SingleDropdownOption,
  { data: 120, label: "120 (2s @ 60fps)" } as SingleDropdownOption,
  { data: 250, label: "250 (~4s @ 60fps)" } as SingleDropdownOption
];

// B-frames options (0 = encoder default which is typically 0)
const BFRAMES_OPTIONS: DropdownOption[] = [
  { data: 0, label: "Default (0)" } as SingleDropdownOption,
  { data: 1, label: "1" } as SingleDropdownOption,
  { data: 2, label: "2" } as SingleDropdownOption,
  { data: 3, label: "3" } as SingleDropdownOption
];

// Webcam overlay position options
const WEBCAM_POSITION_OPTIONS: DropdownOption[] = [
  { data: "top-left", label: "Top Left" } as SingleDropdownOption,
  { data: "top-right", label: "Top Right" } as SingleDropdownOption,
  { data: "bottom-left", label: "Bottom Left" } as SingleDropdownOption,
  { data: "bottom-right", label: "Bottom Right" } as SingleDropdownOption
];

// Webcam overlay size options (fraction of output width)
const WEBCAM_SIZE_OPTIONS: DropdownOption[] = [
  { data: "small", label: "Small" } as SingleDropdownOption,
  { data: "medium", label: "Medium" } as SingleDropdownOption,
  { data: "large", label: "Large" } as SingleDropdownOption
];

// Timer overlay mode options
const TIMER_MODE_OPTIONS: DropdownOption[] = [
  { data: "elapsed", label: "Stream Elapsed" } as SingleDropdownOption,
  { data: "clock", label: "Wall Clock" } as SingleDropdownOption
];

// Scene card options (empty = off / show live gameplay)
const SCENE_CARD_OPTIONS: DropdownOption[] = [
  { data: "", label: "Off (Live Gameplay)" } as SingleDropdownOption,
  { data: "brb", label: "Be Right Back" } as SingleDropdownOption,
  { data: "starting", label: "Starting Soon" } as SingleDropdownOption,
  { data: "ending", label: "Ending" } as SingleDropdownOption,
  { data: "custom", label: "Custom Text" } as SingleDropdownOption
];

// Plugin name, as registered with Decky (matches plugin.json "name").
const PLUGIN_NAME = "EM Decky Streamer";

interface UpdateInfo {
  configured: boolean;
  base_url: string;
  current_version: string;
  latest_version: string;
  update_available: boolean;
  error: string;
}

// Helper function to safely get an option from the list, always returning a valid option
const getSelectedOption = <T,>(options: DropdownOption[], value: T | null | undefined): DropdownOption => {
  if (value === null || value === undefined) {
    return options[0];
  }
  const found = options.find(o => o.data === value);
  return found || options[0];
};

class DeckyStreamerLogic {
  serverAPI: ServerAPI;

  constructor(serverAPI: ServerAPI) {
    this.serverAPI = serverAPI;
  }

  notify = async (message: string, duration: number = 1000, body: string = "") => {
    if (!body) {
      body = message;
    }
    await this.serverAPI.toaster.toast({
      title: message,
      body: body,
      duration: duration,
      critical: true
    });
  }

  toggleMicrophone = async (microphoneEnabled: boolean) => {
    if (!microphoneEnabled) {
      await this.serverAPI.callPluginMethod('enable_microphone', {});
    } else {
      await this.serverAPI.callPluginMethod('disable_microphone', {});
    }
  }

  updateMicGain = async (newMicGain: number) => {
    await this.serverAPI.callPluginMethod('update_mic_gain', { new_gain: newMicGain });
  }

  updateNoiseReductionPercent = async (newNoiseReductionPercent: number) => {
    await this.serverAPI.callPluginMethod('update_noise_reduction_percent', { new_percent: newNoiseReductionPercent });
  }

  getParsedMicSources = async () => {
    return JSON.parse((await this.serverAPI.callPluginMethod('get_mic_sources', {})).result as string);
  }
}

const DeckyStreamer: VFC<{ serverAPI: ServerAPI, logic: DeckyStreamerLogic }> = ({ serverAPI, logic }) => {
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isStreaming, setStreaming] = useState(false);
  const [streamDuration, setStreamDuration] = useState(0);
  const [streamError, setStreamError] = useState(false);
  const [streamErrorMessage, setStreamErrorMessage] = useState("");
  const [microphoneEnabled, setMicrophone] = useState(false);
  const [micGain, setMicGain] = useState(13);
  const [isEnhancedNoiseCancellation, setEnhancedNoiseCancellation] = useState(false);
  const [noiseReductionPercent, setNoiseReductionPercent] = useState(50);
  const [micSource, setMicSource] = useState({ data: "NA", label: "Default Mic" });
  const [micSourcesList, setMicSourcesList] = useState([{ data: "NA", label: "Default Mic" }]);

  // Stream settings
  const [selectedPlatform, setSelectedPlatform] = useState("twitch");
  const [customRtmpUrl, setCustomRtmpUrl] = useState("");
  const [streamKey, setStreamKey] = useState("");
  const [videoBitrate, setVideoBitrate] = useState(4500);
  const [selectedResolution, setSelectedResolution] = useState("720p");
  const [selectedAudioBitrate, setSelectedAudioBitrate] = useState(160);
  const [selectedFramerate, setSelectedFramerate] = useState(60);

  // Advanced settings
  const [keyframeInterval, setKeyframeInterval] = useState(0);
  const [bframes, setBframes] = useState(0);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [detectedResolution, setDetectedResolution] = useState("");

  // Webcam overlay settings
  const [webcamEnabled, setWebcamEnabled] = useState(false);
  const [webcamDevice, setWebcamDevice] = useState("");
  const [webcamDeviceList, setWebcamDeviceList] = useState<{ data: string; label: string }[]>([{ data: "", label: "Auto (first detected)" }]);
  const [webcamPosition, setWebcamPosition] = useState("bottom-right");
  const [webcamSize, setWebcamSize] = useState("medium");

  // Overlay settings
  const [overlayTextEnabled, setOverlayTextEnabled] = useState(false);
  const [overlayText, setOverlayText] = useState("");
  const [overlayTextPosition, setOverlayTextPosition] = useState("top-left");
  const [overlayTextSize, setOverlayTextSize] = useState("medium");
  const [overlayTimerEnabled, setOverlayTimerEnabled] = useState(false);
  const [overlayTimerMode, setOverlayTimerMode] = useState("elapsed");
  const [overlayTimerPosition, setOverlayTimerPosition] = useState("top-right");
  const [overlayLogoEnabled, setOverlayLogoEnabled] = useState(false);
  const [overlayLogoPosition, setOverlayLogoPosition] = useState("bottom-left");
  const [logoPresent, setLogoPresent] = useState(false);

  // Recording + scene cards
  const [recordingEnabled, setRecordingEnabled] = useState(false);
  const [sceneCard, setSceneCard] = useState("");
  const [sceneCardCustomText, setSceneCardCustomText] = useState("");

  // Self-update
  const [updateInfo, setUpdateInfo] = useState<UpdateInfo | null>(null);
  const [updateBusy, setUpdateBusy] = useState(false);

  // Build resolution options with dynamic native label
  const getResolutionOptions = (): DropdownOption[] => {
    return BASE_RESOLUTION_OPTIONS.map(opt => {
      if (opt.data === "native" && detectedResolution) {
        return { data: "native", label: `Native (${detectedResolution})` } as SingleDropdownOption;
      }
      return opt;
    });
  };

  // Get the effective RTMP URL based on selection
  const getEffectiveRtmpUrl = (): string => {
    if (selectedPlatform === "custom") {
      return customRtmpUrl;
    }
    return STREAMING_PLATFORMS[selectedPlatform as keyof typeof STREAMING_PLATFORMS]?.url || "";
  };

  const initState = async () => {
    try {
      const getIsStreamingResponse = await serverAPI.callPluginMethod('is_streaming', {});
      setStreaming(getIsStreamingResponse.result === true);

      const getMicEnabled = await serverAPI.callPluginMethod('is_mic_enabled', {});
      setMicrophone(getMicEnabled.result === true);

      const getMicGain = await serverAPI.callPluginMethod('get_mic_gain', {});
      setMicGain(typeof getMicGain.result === 'number' ? getMicGain.result : 13);

      const getEnhancedNoiseCancellation = await serverAPI.callPluginMethod('enhanced_noise_binary_exists', {});
      setEnhancedNoiseCancellation(getEnhancedNoiseCancellation.result === true);

      const getNoiseReductionPercent = await serverAPI.callPluginMethod('get_noise_reduction_percent', {});
      setNoiseReductionPercent(typeof getNoiseReductionPercent.result === 'number' ? getNoiseReductionPercent.result : 50);

      let getMicSource = await serverAPI.callPluginMethod('get_mic_source', {});
      const micSourceResult = getMicSource.result as string;
      if (!micSourceResult || micSourceResult === "NA") {
        getMicSource = await serverAPI.callPluginMethod('get_default_mic', {});
        setMicSource({ data: getMicSource.result as string || "NA", label: "Default Mic" });
      } else if (micSourceResult.includes("alsa_input")) {
        setMicSource({ data: micSourceResult, label: "Default Mic" });
      } else {
        setMicSource({ data: micSourceResult, label: micSourceResult });
      }

      // Load stream settings
      const getPlatform = await serverAPI.callPluginMethod('get_platform', {});
      const platform = getPlatform.result as string;
      if (platform && Object.keys(STREAMING_PLATFORMS).includes(platform)) {
        setSelectedPlatform(platform);
      } else {
        setSelectedPlatform("twitch"); // Ensure we always have a valid platform
      }

      const getCustomUrl = await serverAPI.callPluginMethod('get_custom_rtmp_url', {});
      setCustomRtmpUrl(getCustomUrl.result as string || "");

      const getStreamKey = await serverAPI.callPluginMethod('get_stream_key', {});
      setStreamKey(getStreamKey.result as string || "");

      const getVideoBitrate = await serverAPI.callPluginMethod('get_video_bitrate', {});
      setVideoBitrate(typeof getVideoBitrate.result === 'number' && getVideoBitrate.result > 0 ? getVideoBitrate.result : 4500);

      const getAudioBitrate = await serverAPI.callPluginMethod('get_audio_bitrate', {});
      const audioBitrateResult = getAudioBitrate.result as number;
      // Ensure it's a valid option
      const validAudioBitrates = [96, 128, 160, 192, 256];
      setSelectedAudioBitrate(validAudioBitrates.includes(audioBitrateResult) ? audioBitrateResult : 160);

      const getResolution = await serverAPI.callPluginMethod('get_resolution', {});
      const resolutionResult = getResolution.result as string;
      // Ensure it's a valid option
      const validResolutions = ["native", "720p", "800p", "1080p"];
      setSelectedResolution(validResolutions.includes(resolutionResult) ? resolutionResult : "720p");

      const getFramerate = await serverAPI.callPluginMethod('get_framerate', {});
      const framerateResult = getFramerate.result as number;
      // Ensure it's a valid option
      const validFramerates = [30, 60];
      setSelectedFramerate(validFramerates.includes(framerateResult) ? framerateResult : 60);

      // Load advanced settings
      const getKeyframeInterval = await serverAPI.callPluginMethod('get_keyframe_interval', {});
      const keyframeResult = getKeyframeInterval.result as number;
      const validKeyframes = [0, 30, 60, 120, 250];
      setKeyframeInterval(validKeyframes.includes(keyframeResult) ? keyframeResult : 0);

      const getBframes = await serverAPI.callPluginMethod('get_bframes', {});
      const bframesResult = getBframes.result as number;
      const validBframes = [0, 1, 2, 3];
      setBframes(validBframes.includes(bframesResult) ? bframesResult : 0);

      // Get detected display resolution
      const getDetectedRes = await serverAPI.callPluginMethod('get_detected_resolution', {});
      setDetectedResolution(getDetectedRes.result as string || "");

      // Load webcam overlay settings
      const getWebcamEnabled = await serverAPI.callPluginMethod('is_webcam_enabled', {});
      setWebcamEnabled(getWebcamEnabled.result === true);

      const getWebcamDevice = await serverAPI.callPluginMethod('get_webcam_device', {});
      setWebcamDevice(getWebcamDevice.result as string || "");

      const getWebcamPosition = await serverAPI.callPluginMethod('get_webcam_position', {});
      const positionResult = getWebcamPosition.result as string;
      const validPositions = ["top-left", "top-right", "bottom-left", "bottom-right"];
      setWebcamPosition(validPositions.includes(positionResult) ? positionResult : "bottom-right");

      const getWebcamSize = await serverAPI.callPluginMethod('get_webcam_size', {});
      const sizeResult = getWebcamSize.result as string;
      const validSizes = ["small", "medium", "large"];
      setWebcamSize(validSizes.includes(sizeResult) ? sizeResult : "medium");

      // Load overlay settings
      const ov = JSON.parse((await serverAPI.callPluginMethod('get_overlay_settings', {})).result as string);
      setOverlayTextEnabled(ov.text_enabled === true);
      setOverlayText(ov.text || "");
      setOverlayTextPosition(ov.text_position || "top-left");
      setOverlayTextSize(ov.text_size || "medium");
      setOverlayTimerEnabled(ov.timer_enabled === true);
      setOverlayTimerMode(ov.timer_mode || "elapsed");
      setOverlayTimerPosition(ov.timer_position || "top-right");
      setOverlayLogoEnabled(ov.logo_enabled === true);
      setOverlayLogoPosition(ov.logo_position || "bottom-left");
      setLogoPresent(ov.logo_present === true);

      // Load recording + scene card state
      const rec = JSON.parse((await serverAPI.callPluginMethod('get_recording_status', {})).result as string);
      setRecordingEnabled(rec.enabled === true);
      const sc = await serverAPI.callPluginMethod('get_scene_card', {});
      setSceneCard(sc.result as string || "");
      const scText = await serverAPI.callPluginMethod('get_scene_card_custom_text', {});
      setSceneCardCustomText(scText.result as string || "");

      // Load current/available version (best-effort; network call).
      try {
        const upd = await serverAPI.callPluginMethod('get_update_info', {});
        setUpdateInfo(JSON.parse(upd.result as string) as UpdateInfo);
      } catch { /* ignore */ }
    } finally {
      setIsLoading(false);
    }
  };

  const formatDuration = (seconds: number): string => {
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const secs = seconds % 60;
    return `${hours.toString().padStart(2, '0')}:${minutes.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  };

  // Text input modal component for cleaner keyboard handling
  const TextInputModal = ({ title, currentValue, onSubmit, isPassword, closeModal }: {
    title: string;
    currentValue: string;
    onSubmit: (value: string) => void;
    isPassword: boolean;
    closeModal?: () => void;
  }) => {
    const [value, setValue] = useState(currentValue);
    const [reveal, setReveal] = useState(false);
    
    return (
      <ConfirmModal
        strTitle={title}
        strDescription={isPassword ? "Enter your stream key" : "Enter the URL"}
        onOK={() => {
          onSubmit(value);
          closeModal?.();
        }}
        onCancel={() => closeModal?.()}
        bAllowFullSize={true}
      >
        <div style={{ padding: '10px 0' }}>
          <TextField
            value={value}
            onChange={(e) => setValue(e.target.value)}
            bIsPassword={isPassword && !reveal}
            focusOnMount={true}
          />
          {isPassword && (
            <ToggleField
              label="Reveal key"
              checked={reveal}
              onChange={(e) => setReveal(e)}
            />
          )}
        </div>
      </ConfirmModal>
    );
  };

  // Show text input modal using Steam's keyboard
  const showTextInputModal = (title: string, currentValue: string, onSubmit: (value: string) => void, isPassword: boolean = false) => {
    showModal(
      <TextInputModal
        title={title}
        currentValue={currentValue}
        onSubmit={onSubmit}
        isPassword={isPassword}
      />
    );
  };

  const streamButtonPress = async () => {
    if (!isStreaming) {
      const effectiveUrl = getEffectiveRtmpUrl();
      if (!effectiveUrl) {
        logic.notify("Error", 2000, "Please configure RTMP URL first");
        return;
      }
      if (!streamKey) {
        logic.notify("Error", 2000, "Please enter your stream key");
        return;
      }
      // Clear any previous error state
      setStreamError(false);
      setStreamErrorMessage("");
      await serverAPI.callPluginMethod('clear_stream_error', {});
      
      setStreaming(true);
      const result = await serverAPI.callPluginMethod('start_streaming', {});
      if (result.result) {
        const platformOption = PLATFORM_OPTIONS.find(p => p.data === selectedPlatform);
        const platformName = platformOption?.label || "RTMP";
        logic.notify("Stream Started", 1500, `Now live on ${platformName}!`);
        Router.CloseSideMenus();
      } else {
        setStreaming(false);
        logic.notify("Stream Failed", 2000, "Could not start stream");
      }
    } else {
      await serverAPI.callPluginMethod('stop_streaming', {});
      setStreaming(false);
      setStreamError(false);
      setStreamErrorMessage("");
      logic.notify("Stream Ended", 1500, "Stream has been stopped");
    }
  };

  const microphoneToggled = async () => {
    logic.toggleMicrophone(microphoneEnabled);
  };

  const changeMicGain = async () => {
    logic.updateMicGain(micGain);
  };

  const changeNoiseReductionPercent = async () => {
    logic.updateNoiseReductionPercent(noiseReductionPercent);
  };

  const getMicSources = async () => {
    const parsedMicSources = await logic.getParsedMicSources();
    setMicSourcesList(parsedMicSources);
  };

  const getWebcamDevices = async () => {
    const response = await serverAPI.callPluginMethod('get_webcam_devices', {});
    try {
      const parsed = JSON.parse(response.result as string);
      if (Array.isArray(parsed) && parsed.length > 0) {
        setWebcamDeviceList(parsed);
      }
    } catch {
      // Keep existing list on parse failure
    }
  };

  const getStreamButtonText = (): string => {
    if (!isStreaming) {
      return "Start Streaming";
    } else {
      return "Stop Streaming";
    }
  };

  const canStream = (): boolean => {
    const effectiveUrl = getEffectiveRtmpUrl();
    return effectiveUrl.length > 0 && streamKey.length > 0;
  };

  const handlePlatformChange = async (platform: string) => {
    setSelectedPlatform(platform);
    await serverAPI.callPluginMethod('set_platform', { platform });
    // Update the effective RTMP URL on the backend
    const url = STREAMING_PLATFORMS[platform as keyof typeof STREAMING_PLATFORMS]?.url || "";
    if (platform !== "custom") {
      serverAPI.callPluginMethod('set_rtmp_url', { rtmp_url: url });
    }
    // Show the key stored for the newly selected platform (masked).
    const keyResp = await serverAPI.callPluginMethod('get_stream_key', {});
    setStreamKey(keyResp.result as string || "");
  };

  const importKeysFromFile = async () => {
    const resp = await serverAPI.callPluginMethod('import_keys_from_file', {});
    let result: { ok: boolean; imported: string[]; message: string; path: string };
    try {
      result = JSON.parse(resp.result as string);
    } catch {
      logic.notify("Import Failed", 3000, "Could not read import result");
      return;
    }
    if (result.ok) {
      // Refresh key display for the current platform and custom URL.
      const keyResp = await serverAPI.callPluginMethod('get_stream_key', {});
      setStreamKey(keyResp.result as string || "");
      const customResp = await serverAPI.callPluginMethod('get_custom_rtmp_url', {});
      setCustomRtmpUrl(customResp.result as string || "");
      logic.notify("Keys Imported", 2500, result.message);
    } else {
      logic.notify("Import", 5000, result.message);
    }
  };

  const checkForUpdates = async () => {
    setUpdateBusy(true);
    try {
      const resp = await serverAPI.callPluginMethod('get_update_info', {});
      const info = JSON.parse(resp.result as string) as UpdateInfo;
      setUpdateInfo(info);
      return info;
    } catch {
      return null;
    } finally {
      setUpdateBusy(false);
    }
  };

  const runUpdate = async () => {
    setUpdateBusy(true);
    try {
      const resp = await serverAPI.callPluginMethod('update_plugin', {});
      const res = JSON.parse(resp.result as string) as { ok: boolean; message: string; version: string };
      if (!res.ok) {
        logic.notify("Update Failed", 4000, res.message);
        return;
      }
      logic.notify("Update Installed", 3000, `Reloading ${res.version ? "v" + res.version : "plugin"}…`);
      // Prefer Decky's native hot-reload (no root); fall back to a Decky restart.
      // Decky injects DeckyPluginLoader at runtime; it isn't in the lib's types.
      const loader = (window as unknown as {
        DeckyPluginLoader?: { importPlugin?: (name: string) => Promise<void> };
      }).DeckyPluginLoader;
      if (loader?.importPlugin) {
        try {
          await loader.importPlugin(PLUGIN_NAME);
          return;
        } catch { /* fall through to restart */ }
      }
      await serverAPI.callPluginMethod('request_restart', {});
      logic.notify("Restarting Decky", 4000, "Finishing update…");
    } finally {
      setUpdateBusy(false);
    }
  };

  // Update stream duration every second when streaming
  useEffect(() => {
    let interval: NodeJS.Timeout | null = null;
    
    // Poll for stream status every second when streaming, every 2 seconds otherwise
    const pollInterval = isStreaming ? 1000 : 2000;
    
    interval = setInterval(async () => {
      const status = await serverAPI.callPluginMethod('get_stream_status', {});
      const statusResult = status.result as { streaming: boolean; error: boolean; error_message: string; duration: number } | null;
      
      if (statusResult) {
        // Update streaming state if it changed (e.g., process crashed)
        if (statusResult.streaming !== isStreaming) {
          setStreaming(statusResult.streaming);
        }
        
        // Update duration
        setStreamDuration(statusResult.duration);
        
        // Handle errors
        if (statusResult.error && !streamError) {
          setStreamError(true);
          setStreamErrorMessage(statusResult.error_message || "Stream connection lost");
          logic.notify("Stream Error", 5000, statusResult.error_message || "Stream connection lost");
        }
      }
    }, pollInterval);

    // Reset duration when not streaming
    if (!isStreaming) {
      setStreamDuration(0);
    }

    return () => {
      if (interval) clearInterval(interval);
    };
  }, [isStreaming, serverAPI, streamError, logic]);

  useEffect(() => {
    initState();
  }, []);

  if (isLoading) {
    return (
      <div>
        <PanelSection title="EM Decky Streamer">
          <PanelSectionRow>
            <div style={{ textAlign: 'center', padding: '20px' }}>
              Loading settings...
            </div>
          </PanelSectionRow>
        </PanelSection>
      </div>
    );
  }

  return (
    <div>
      <PanelSection title="Stream Control">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!canStream()}
            onClick={() => { streamButtonPress(); }}
          >
            {getStreamButtonText()}
          </ButtonItem>
        </PanelSectionRow>

        {isStreaming && (
          <PanelSectionRow>
            <div style={{ textAlign: 'center', color: '#ff4444', fontWeight: 'bold' }}>
              🔴 LIVE - {formatDuration(streamDuration)}
            </div>
          </PanelSectionRow>
        )}

        {streamError && !isStreaming && (
          <PanelSectionRow>
            <div style={{ textAlign: 'center', color: '#ffaa00', padding: '8px', backgroundColor: 'rgba(255, 170, 0, 0.1)', borderRadius: '4px' }}>
              ⚠️ Stream ended: {streamErrorMessage || "Connection lost"}
            </div>
          </PanelSectionRow>
        )}
      </PanelSection>

      <PanelSection title="Stream Settings">
        <PanelSectionRow>
          <Dropdown
            rgOptions={PLATFORM_OPTIONS}
            selectedOption={getSelectedOption(PLATFORM_OPTIONS, selectedPlatform)}
            strDefaultLabel={getSelectedOption(PLATFORM_OPTIONS, selectedPlatform).label as string}
            disabled={isStreaming}
            onChange={(option) => handlePlatformChange(option.data as string)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Select your streaming platform
          </div>
        </PanelSectionRow>

        {selectedPlatform === "custom" && (
          <>
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={isStreaming}
                onClick={() => {
                  showTextInputModal("RTMP URL", customRtmpUrl, async (value) => {
                    setCustomRtmpUrl(value);
                    await serverAPI.callPluginMethod('set_custom_rtmp_url', { rtmp_url: value });
                    await serverAPI.callPluginMethod('set_rtmp_url', { rtmp_url: value });
                  });
                }}
              >
                {customRtmpUrl ? "••••••••••••" : "Tap to enter RTMP URL..."}
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                Tap to enter your custom RTMP server URL
              </div>
            </PanelSectionRow>
          </>
        )}

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={isStreaming}
            onClick={async () => {
              // Prefill with the real key for the current platform so it can be edited/verified.
              const resp = await serverAPI.callPluginMethod('get_stream_key', { reveal: true });
              const realKey = resp.result as string || "";
              showTextInputModal("Stream Key", realKey, async (value) => {
                await serverAPI.callPluginMethod('set_stream_key', { stream_key: value });
                const masked = await serverAPI.callPluginMethod('get_stream_key', {});
                setStreamKey(masked.result as string || "");
              }, true);
            }}
          >
            {streamKey ? "••••••••••••" : "Tap to enter Stream Key..."}
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Stored per platform — {getSelectedOption(PLATFORM_OPTIONS, selectedPlatform).label as string} key. Get it from your platform's dashboard.
          </div>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={isStreaming}
            onClick={importKeysFromFile}
          >
            Import Keys From File
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            A template is created at ~/homebrew/data/em-decky-streamer/stream_keys.json on install. Edit it in Desktop Mode, then tap to import.
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <SliderField
            label="Video Bitrate (kbps)"
            value={videoBitrate}
            min={1000}
            max={8000}
            step={500}
            disabled={isStreaming}
            showValue={true}
            onChange={async (value) => {
              setVideoBitrate(value);
              await serverAPI.callPluginMethod('set_video_bitrate', { bitrate: value });
            }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Recommended: 4500 for 720p, 6000 for 1080p
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <Dropdown
            rgOptions={getResolutionOptions()}
            selectedOption={getSelectedOption(getResolutionOptions(), selectedResolution)}
            strDefaultLabel={getSelectedOption(getResolutionOptions(), selectedResolution).label as string}
            disabled={isStreaming}
            onChange={(newResolution) => {
              const value = newResolution.data as string;
              setSelectedResolution(value);
              serverAPI.callPluginMethod('set_resolution', { resolution: value });
            }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Output resolution for stream
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <Dropdown
            rgOptions={FRAMERATE_OPTIONS}
            selectedOption={getSelectedOption(FRAMERATE_OPTIONS, selectedFramerate)}
            strDefaultLabel={getSelectedOption(FRAMERATE_OPTIONS, selectedFramerate).label as string}
            disabled={isStreaming}
            onChange={(newFramerate) => {
              const value = newFramerate.data as number;
              setSelectedFramerate(value);
              serverAPI.callPluginMethod('set_framerate', { framerate: value });
            }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Output framerate for stream
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <Dropdown
            rgOptions={AUDIO_BITRATE_OPTIONS}
            selectedOption={getSelectedOption(AUDIO_BITRATE_OPTIONS, selectedAudioBitrate)}
            strDefaultLabel={getSelectedOption(AUDIO_BITRATE_OPTIONS, selectedAudioBitrate).label as string}
            disabled={isStreaming}
            onChange={(newBitrate) => {
              const value = newBitrate.data as number;
              setSelectedAudioBitrate(value);
              serverAPI.callPluginMethod('set_audio_bitrate', { bitrate: value });
            }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Audio bitrate for stream
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label="Show Advanced Options"
            checked={showAdvanced}
            onChange={(e) => setShowAdvanced(e)}
          />
        </PanelSectionRow>

        {showAdvanced && (
          <>
            <PanelSectionRow>
              <Dropdown
                rgOptions={KEYFRAME_INTERVAL_OPTIONS}
                selectedOption={getSelectedOption(KEYFRAME_INTERVAL_OPTIONS, keyframeInterval)}
                strDefaultLabel={getSelectedOption(KEYFRAME_INTERVAL_OPTIONS, keyframeInterval).label as string}
                disabled={isStreaming}
                onChange={(option) => {
                  const value = option.data as number;
                  setKeyframeInterval(value);
                  serverAPI.callPluginMethod('set_keyframe_interval', { interval: value });
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                GOP size (keyframe frequency)
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <Dropdown
                rgOptions={BFRAMES_OPTIONS}
                selectedOption={getSelectedOption(BFRAMES_OPTIONS, bframes)}
                strDefaultLabel={getSelectedOption(BFRAMES_OPTIONS, bframes).label as string}
                disabled={isStreaming}
                onChange={(option) => {
                  const value = option.data as number;
                  setBframes(value);
                  serverAPI.callPluginMethod('set_bframes', { bframes: value });
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                B-frames improve quality but add latency
              </div>
            </PanelSectionRow>
          </>
        )}

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={isStreaming || isRefreshing}
            onClick={async () => {
              setIsRefreshing(true);
              try {
                // Force reload from backend
                await serverAPI.callPluginMethod('loadConfig', {});
                // Small delay to ensure backend has loaded
                await new Promise(resolve => setTimeout(resolve, 100));
                // Reload all state
                await initState();
                logic.notify("Settings Refreshed", 1500, "Settings reloaded from config");
              } finally {
                setIsRefreshing(false);
              }
            }}
          >
            {isRefreshing ? "⏳ Refreshing..." : "🔄 Refresh Settings"}
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Reload settings from config file
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Microphone">
        <PanelSectionRow>
          <ToggleField
            label="Enable Microphone"
            checked={microphoneEnabled}
            onChange={(e) => { setMicrophone(e); microphoneToggled(); }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Include echo-cancelled microphone in stream
          </div>
        </PanelSectionRow>

        {microphoneEnabled && (
          <>
            <PanelSectionRow>
              <SliderField
                label="Mic Gain (dB)"
                value={micGain}
                min={0}
                max={30}
                step={1}
                showValue={true}
                onChange={(e) => { setMicGain(e); changeMicGain(); }}
              />
            </PanelSectionRow>

            {isEnhancedNoiseCancellation && (
              <PanelSectionRow>
                <SliderField
                  label="Noise Reduction %"
                  value={noiseReductionPercent}
                  min={0}
                  max={100}
                  step={5}
                  showValue={true}
                  onChange={(e) => { setNoiseReductionPercent(e); changeNoiseReductionPercent(); }}
                />
              </PanelSectionRow>
            )}

            <PanelSectionRow>
              <Dropdown
                rgOptions={micSourcesList}
                selectedOption={micSourcesList.find(m => m.data === micSource.data) || micSourcesList[0]}
                strDefaultLabel={micSource.label || "Default Mic"}
                onMenuWillOpen={async (showMenu: () => void) => {
                  await getMicSources();
                  showMenu();
                }}
                onChange={(newSource) => {
                  setMicSource({ data: newSource.data as string, label: newSource.label as string });
                  serverAPI.callPluginMethod('set_mic_source', { new_mic_source: newSource.data });
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                Select the Microphone Source
              </div>
            </PanelSectionRow>
          </>
        )}
      </PanelSection>

      <PanelSection title="Webcam Overlay">
        <PanelSectionRow>
          <ToggleField
            label="Enable Webcam"
            checked={webcamEnabled}
            disabled={isStreaming}
            onChange={(e) => {
              setWebcamEnabled(e);
              serverAPI.callPluginMethod('set_webcam_enabled', { enabled: e });
            }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Composite your webcam into a corner of the stream (picture-in-picture)
          </div>
        </PanelSectionRow>

        {webcamEnabled && (
          <>
            <PanelSectionRow>
              <Dropdown
                rgOptions={webcamDeviceList}
                selectedOption={webcamDeviceList.find(d => d.data === webcamDevice) || webcamDeviceList[0]}
                strDefaultLabel={webcamDeviceList.find(d => d.data === webcamDevice)?.label || "Auto (first detected)"}
                disabled={isStreaming}
                onMenuWillOpen={async (showMenu: () => void) => {
                  await getWebcamDevices();
                  showMenu();
                }}
                onChange={(newDevice) => {
                  const value = newDevice.data as string;
                  setWebcamDevice(value);
                  serverAPI.callPluginMethod('set_webcam_device', { device: value });
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                Select the webcam capture device
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <Dropdown
                rgOptions={WEBCAM_POSITION_OPTIONS}
                selectedOption={getSelectedOption(WEBCAM_POSITION_OPTIONS, webcamPosition)}
                strDefaultLabel={getSelectedOption(WEBCAM_POSITION_OPTIONS, webcamPosition).label as string}
                disabled={isStreaming}
                onChange={(option) => {
                  const value = option.data as string;
                  setWebcamPosition(value);
                  serverAPI.callPluginMethod('set_webcam_position', { position: value });
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                Corner to place the webcam overlay
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <Dropdown
                rgOptions={WEBCAM_SIZE_OPTIONS}
                selectedOption={getSelectedOption(WEBCAM_SIZE_OPTIONS, webcamSize)}
                strDefaultLabel={getSelectedOption(WEBCAM_SIZE_OPTIONS, webcamSize).label as string}
                disabled={isStreaming}
                onChange={(option) => {
                  const value = option.data as string;
                  setWebcamSize(value);
                  serverAPI.callPluginMethod('set_webcam_size', { size: value });
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                Overlay size (relative to stream width)
              </div>
            </PanelSectionRow>

            {isStreaming && (
              <PanelSectionRow>
                <div style={{ fontSize: '12px', color: '#888' }}>
                  Stop the stream to change webcam settings
                </div>
              </PanelSectionRow>
            )}
          </>
        )}
      </PanelSection>

      <PanelSection title="Overlays">
        <PanelSectionRow>
          <ToggleField
            label="Show Text"
            checked={overlayTextEnabled}
            disabled={isStreaming}
            onChange={(e) => { setOverlayTextEnabled(e); serverAPI.callPluginMethod('set_overlay_text_enabled', { enabled: e }); }}
          />
        </PanelSectionRow>
        {overlayTextEnabled && (
          <>
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={isStreaming}
                onClick={() => {
                  showTextInputModal("Overlay Text", overlayText, async (value) => {
                    setOverlayText(value);
                    await serverAPI.callPluginMethod('set_overlay_text', { text: value });
                  });
                }}
              >
                {overlayText ? overlayText : "Tap to enter overlay text..."}
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <Dropdown
                rgOptions={WEBCAM_POSITION_OPTIONS}
                selectedOption={getSelectedOption(WEBCAM_POSITION_OPTIONS, overlayTextPosition)}
                strDefaultLabel={getSelectedOption(WEBCAM_POSITION_OPTIONS, overlayTextPosition).label as string}
                disabled={isStreaming}
                onChange={(o) => { const v = o.data as string; setOverlayTextPosition(v); serverAPI.callPluginMethod('set_overlay_text_position', { position: v }); }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <Dropdown
                rgOptions={WEBCAM_SIZE_OPTIONS}
                selectedOption={getSelectedOption(WEBCAM_SIZE_OPTIONS, overlayTextSize)}
                strDefaultLabel={getSelectedOption(WEBCAM_SIZE_OPTIONS, overlayTextSize).label as string}
                disabled={isStreaming}
                onChange={(o) => { const v = o.data as string; setOverlayTextSize(v); serverAPI.callPluginMethod('set_overlay_text_size', { size: v }); }}
              />
            </PanelSectionRow>
          </>
        )}

        <PanelSectionRow>
          <ToggleField
            label="Show Timer"
            checked={overlayTimerEnabled}
            disabled={isStreaming}
            onChange={(e) => { setOverlayTimerEnabled(e); serverAPI.callPluginMethod('set_overlay_timer_enabled', { enabled: e }); }}
          />
        </PanelSectionRow>
        {overlayTimerEnabled && (
          <>
            <PanelSectionRow>
              <Dropdown
                rgOptions={TIMER_MODE_OPTIONS}
                selectedOption={getSelectedOption(TIMER_MODE_OPTIONS, overlayTimerMode)}
                strDefaultLabel={getSelectedOption(TIMER_MODE_OPTIONS, overlayTimerMode).label as string}
                disabled={isStreaming}
                onChange={(o) => { const v = o.data as string; setOverlayTimerMode(v); serverAPI.callPluginMethod('set_overlay_timer_mode', { mode: v }); }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <Dropdown
                rgOptions={WEBCAM_POSITION_OPTIONS}
                selectedOption={getSelectedOption(WEBCAM_POSITION_OPTIONS, overlayTimerPosition)}
                strDefaultLabel={getSelectedOption(WEBCAM_POSITION_OPTIONS, overlayTimerPosition).label as string}
                disabled={isStreaming}
                onChange={(o) => { const v = o.data as string; setOverlayTimerPosition(v); serverAPI.callPluginMethod('set_overlay_timer_position', { position: v }); }}
              />
            </PanelSectionRow>
          </>
        )}

        <PanelSectionRow>
          <ToggleField
            label="Show Logo"
            checked={overlayLogoEnabled}
            disabled={isStreaming}
            onChange={(e) => { setOverlayLogoEnabled(e); serverAPI.callPluginMethod('set_overlay_logo_enabled', { enabled: e }); }}
          />
        </PanelSectionRow>
        {overlayLogoEnabled && (
          <>
            <PanelSectionRow>
              <Dropdown
                rgOptions={WEBCAM_POSITION_OPTIONS}
                selectedOption={getSelectedOption(WEBCAM_POSITION_OPTIONS, overlayLogoPosition)}
                strDefaultLabel={getSelectedOption(WEBCAM_POSITION_OPTIONS, overlayLogoPosition).label as string}
                disabled={isStreaming}
                onChange={(o) => { const v = o.data as string; setOverlayLogoPosition(v); serverAPI.callPluginMethod('set_overlay_logo_position', { position: v }); }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: logoPresent ? '#888' : '#ffaa00' }}>
                {logoPresent
                  ? "Using ~/homebrew/data/em-decky-streamer/logo.png"
                  : "Place a PNG at ~/homebrew/data/em-decky-streamer/logo.png (Desktop Mode)"}
              </div>
            </PanelSectionRow>
          </>
        )}
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Overlays apply when the stream starts
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Recording">
        <PanelSectionRow>
          <ToggleField
            label="Save recording while streaming"
            checked={recordingEnabled}
            disabled={isStreaming}
            onChange={(e) => { setRecordingEnabled(e); serverAPI.callPluginMethod('set_recording_enabled', { enabled: e }); }}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Saves an MKV copy to ~/Videos/em-decky-streamer (shares the stream's encode)
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Scene Cards">
        <PanelSectionRow>
          <Dropdown
            rgOptions={SCENE_CARD_OPTIONS}
            selectedOption={getSelectedOption(SCENE_CARD_OPTIONS, sceneCard)}
            strDefaultLabel={getSelectedOption(SCENE_CARD_OPTIONS, sceneCard).label as string}
            onChange={(o) => { const v = o.data as string; setSceneCard(v); serverAPI.callPluginMethod('set_scene_card', { card: v }); }}
          />
        </PanelSectionRow>
        {sceneCard === "custom" && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() => {
                showTextInputModal("Scene Card Text", sceneCardCustomText, async (value) => {
                  setSceneCardCustomText(value);
                  await serverAPI.callPluginMethod('set_scene_card_custom_text', { text: value });
                  // Re-apply if the custom card is currently active.
                  await serverAPI.callPluginMethod('set_scene_card', { card: 'custom' });
                });
              }}
            >
              {sceneCardCustomText ? sceneCardCustomText : "Tap to enter card text..."}
            </ButtonItem>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Switches a full-screen card on/off live (brief reconnect when toggled while streaming)
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Updates">
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            {updateInfo?.current_version
              ? `Installed: v${updateInfo.current_version}`
              : "Installed version unknown"}
            {updateInfo?.update_available && updateInfo.latest_version
              ? ` → available: v${updateInfo.latest_version}`
              : ""}
          </div>
        </PanelSectionRow>

        {updateInfo && !updateInfo.configured && (
          <PanelSectionRow>
            <div style={{ fontSize: '12px', color: '#ffaa00' }}>
              No update source set. Tap below to enter your bucket URL
              (e.g. https://em-decky-streamer.storage.your-domain).
            </div>
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={updateBusy}
            onClick={async () => {
              const info = await checkForUpdates();
              if (info && !info.error) {
                logic.notify(
                  info.update_available ? "Update Available" : "Up To Date",
                  2500,
                  info.update_available
                    ? `v${info.latest_version} is ready to install`
                    : `You're on the latest build`,
                );
              } else if (info?.error) {
                logic.notify("Update Check", 4000, info.error);
              }
            }}
          >
            {updateBusy ? "⏳ Working…" : "Check for Updates"}
          </ButtonItem>
        </PanelSectionRow>

        {updateInfo?.update_available && (
          <>
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={updateBusy || isStreaming}
                onClick={runUpdate}
              >
                {isStreaming ? "Stop stream to update" : `Update & Reload${updateInfo.latest_version ? " (v" + updateInfo.latest_version + ")" : ""}`}
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <div style={{ fontSize: '12px', color: '#888' }}>
                Downloads the latest build and reloads the plugin. If it doesn't
                come back on its own, fully restart Steam.
              </div>
            </PanelSectionRow>
          </>
        )}

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={updateBusy}
            onClick={() => {
              showTextInputModal("Update Source URL", updateInfo?.base_url || "", async (value) => {
                await serverAPI.callPluginMethod('set_update_base_url', { url: value });
                await checkForUpdates();
              });
            }}
          >
            Set Update Source
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: '12px', color: '#888' }}>
            Usually auto-configured from the published build; override here if needed.
          </div>
        </PanelSectionRow>
      </PanelSection>
    </div>
  );
};

export default definePlugin((serverApi: ServerAPI) => {
  const logic = new DeckyStreamerLogic(serverApi);

  return {
    title: <div className={staticClasses.Title}>EM Decky Streamer</div>,
    content: <DeckyStreamer serverAPI={serverApi} logic={logic} />,
    icon: <FaBroadcastTower />,
    onDismount() {
      // Cleanup if needed
    },
    alwaysRender: true
  };
});
