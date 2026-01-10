/**
 * Types for camera discovery and configuration builder.
 */

export interface DiscoveredDevice {
  ip: string;
  port: number;
  manufacturer?: string;
  model?: string;
  hardware_id?: string;
  scopes: string[];
  xaddrs: string[];
  protocols: string[];
  onvif_port?: number;
  rtsp_port?: number;
  http_port?: number;
}

export interface StreamProfile {
  token: string;
  name: string;
  encoding: string;
  resolution: string;
  fps: number;
  bitrate?: number;
  quality?: number;
  stream_uri?: string;
  audio?: {
    encoding?: string;
    sample_rate?: number;
  } | null;
}

export interface PTZCapability {
  supported: boolean;
  continuous_pan_tilt: boolean;
  continuous_zoom: boolean;
  relative_pan_tilt: boolean;
  relative_zoom: boolean;
  absolute_pan_tilt: boolean;
  absolute_zoom: boolean;
  presets: Array<{ token: string; name: string }>;
  home_supported: boolean;
}

export interface OnvifProbeResult {
  success: boolean;
  error?: string;
  ip: string;
  port: number;
  device: {
    manufacturer?: string;
    model?: string;
    firmware_version?: string;
    serial_number?: string;
    hardware_id?: string;
  };
  profiles: StreamProfile[];
  ptz: PTZCapability;
  capabilities: Record<string, boolean>;
}

export interface StreamTestResult {
  success: boolean;
  url: string;
  error?: string;
  latency_ms?: number;
  video: {
    codec?: string;
    profile?: string;
    resolution?: string;
    fps?: number;
    bitrate?: number;
  };
  audio?: {
    codec?: string;
    channels?: number;
    sample_rate?: number;
  } | null;
  thumbnail_b64?: string;
}

export interface BrandDetectionResult {
  detected: boolean;
  brand?: string;
  model?: string;
  firmware?: string;
  serial?: string;
  ports: {
    rtsp: number;
    onvif: number;
    http: number;
  };
  suggested_rtsp_paths: string[];
  requires_auth: boolean;
  notes?: string;
}

export interface DiscoveryTaskResult {
  status: "running" | "completed" | "error";
  devices: DiscoveredDevice[];
  error?: string;
}

export interface FullSetupResult {
  success: boolean;
  ip: string;
  brand?: BrandDetectionResult;
  onvif?: OnvifProbeResult;
  streams: StreamTestResult[];
  suggested_config?: {
    name: string;
    ip: string;
    main_stream_path: string;
    sub_stream_path?: string;
    rtsp_port: number;
    username: string;
    password: string;
    detect_width: number;
    detect_height: number;
    detect_fps: number;
    onvif_enabled: boolean;
    onvif_port: number;
    ptz_capable: boolean;
  };
}

export interface ConfigTemplate {
  ffmpeg_presets: {
    input: Array<{ name: string; description: string }>;
    hwaccel: Array<{ name: string; description: string }>;
    record: Array<{ name: string; description: string }>;
  };
  detect_resolutions: Array<{ width: number; height: number; name: string }>;
  detect_fps: Array<{ fps: number; name: string }>;
}

export interface GeneratedConfig {
  success: boolean;
  config: Record<string, unknown>;
  yaml: string;
}

// Form types for the config builder
export interface CameraConfigFormValues {
  name: string;
  ip: string;
  mainStreamPath: string;
  subStreamPath?: string;
  rtspPort: number;
  username: string;
  password: string;
  onvifEnabled: boolean;
  onvifPort: number;
  onvifUsername: string;
  onvifPassword: string;
  detectWidth: number;
  detectHeight: number;
  detectFps: number;
  recordEnabled: boolean;
  snapshotsEnabled: boolean;
}
