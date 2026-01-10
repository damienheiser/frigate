import { useCallback, useEffect, useState } from "react";
import axios from "axios";
import { LuRadar, LuRefreshCw, LuWifi, LuCamera, LuSettings } from "react-icons/lu";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import ActivityIndicator from "@/components/indicators/activity-indicator";
import {
  DiscoveredDevice,
  DiscoveryTaskResult,
  FullSetupResult,
} from "@/types/discovery";

interface CameraDiscoveryProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDeviceSelect?: (device: DiscoveredDevice, setupResult?: FullSetupResult) => void;
}

export default function CameraDiscovery({
  open,
  onOpenChange,
  onDeviceSelect,
}: CameraDiscoveryProps) {
  const [isScanning, setIsScanning] = useState(false);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [devices, setDevices] = useState<DiscoveredDevice[]>([]);
  const [subnet, setSubnet] = useState("");
  const [selectedDevice, setSelectedDevice] = useState<DiscoveredDevice | null>(null);
  const [isProbing, setIsProbing] = useState(false);
  const [credentials, setCredentials] = useState({ username: "", password: "" });
  const [setupResult, setSetupResult] = useState<FullSetupResult | null>(null);

  // Poll for discovery results
  useEffect(() => {
    if (!taskId) return;

    const pollInterval = setInterval(async () => {
      try {
        const response = await axios.get<{ success: boolean } & DiscoveryTaskResult>(
          `/config/discover/${taskId}`
        );

        if (response.data.status === "completed") {
          setDevices(response.data.devices);
          setIsScanning(false);
          setTaskId(null);
          toast.success(`Found ${response.data.devices.length} device(s)`);
        } else if (response.data.status === "error") {
          setIsScanning(false);
          setTaskId(null);
          toast.error(response.data.error || "Discovery failed");
        }
      } catch {
        // Continue polling
      }
    }, 1000);

    return () => clearInterval(pollInterval);
  }, [taskId]);

  const startDiscovery = useCallback(async () => {
    setIsScanning(true);
    setDevices([]);

    try {
      const response = await axios.post<{ success: boolean; task_id: string }>(
        "/config/discover",
        {
          subnet: subnet || null,
          timeout: 5.0,
          scan_ports: true,
        }
      );

      if (response.data.success) {
        setTaskId(response.data.task_id);
        toast.info("Scanning network...");
      } else {
        setIsScanning(false);
        toast.error("Failed to start discovery");
      }
    } catch (error) {
      setIsScanning(false);
      toast.error("Failed to start discovery");
    }
  }, [subnet]);

  const probeDevice = useCallback(async (device: DiscoveredDevice) => {
    setSelectedDevice(device);
    setIsProbing(true);
    setSetupResult(null);

    try {
      const response = await axios.post<FullSetupResult>(
        "/config/cameras/full-setup",
        null,
        {
          params: {
            ip: device.ip,
            username: credentials.username,
            password: credentials.password,
          },
        }
      );

      setSetupResult(response.data);

      if (response.data.success) {
        toast.success("Camera probed successfully");
      } else {
        toast.warning("Camera found but no working streams detected");
      }
    } catch {
      toast.error("Failed to probe camera");
    } finally {
      setIsProbing(false);
    }
  }, [credentials]);

  const handleSelectDevice = useCallback(() => {
    if (selectedDevice && onDeviceSelect) {
      onDeviceSelect(selectedDevice, setupResult || undefined);
      onOpenChange(false);
    }
  }, [selectedDevice, setupResult, onDeviceSelect, onOpenChange]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-4xl max-h-[90vh] overflow-hidden flex flex-col">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <LuRadar className="size-5" />
            Camera Discovery
          </DialogTitle>
          <DialogDescription>
            Discover cameras on your network using WS-Discovery and port scanning.
          </DialogDescription>
        </DialogHeader>

        <div className="flex-1 overflow-y-auto space-y-4">
          {/* Scan Controls */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm font-medium">Network Scan</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex gap-4">
                <div className="flex-1">
                  <Label htmlFor="subnet">Subnet (optional)</Label>
                  <Input
                    id="subnet"
                    placeholder="e.g., 192.168.1.0/24"
                    value={subnet}
                    onChange={(e) => setSubnet(e.target.value)}
                    disabled={isScanning}
                  />
                </div>
                <div className="flex items-end">
                  <Button
                    onClick={startDiscovery}
                    disabled={isScanning}
                    className="gap-2"
                  >
                    {isScanning ? (
                      <>
                        <LuRefreshCw className="size-4 animate-spin" />
                        Scanning...
                      </>
                    ) : (
                      <>
                        <LuWifi className="size-4" />
                        Scan Network
                      </>
                    )}
                  </Button>
                </div>
              </div>

              <div className="flex gap-4">
                <div className="flex-1">
                  <Label htmlFor="username">Default Username</Label>
                  <Input
                    id="username"
                    placeholder="admin"
                    value={credentials.username}
                    onChange={(e) =>
                      setCredentials((c) => ({ ...c, username: e.target.value }))
                    }
                  />
                </div>
                <div className="flex-1">
                  <Label htmlFor="password">Default Password</Label>
                  <Input
                    id="password"
                    type="password"
                    placeholder="password"
                    value={credentials.password}
                    onChange={(e) =>
                      setCredentials((c) => ({ ...c, password: e.target.value }))
                    }
                  />
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Loading State */}
          {isScanning && (
            <div className="flex items-center justify-center py-8">
              <ActivityIndicator />
              <span className="ml-2 text-muted-foreground">
                Scanning network for cameras...
              </span>
            </div>
          )}

          {/* Device List */}
          {devices.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm font-medium">
                  Discovered Devices ({devices.length})
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="space-y-2">
                  {devices.map((device) => (
                    <DeviceCard
                      key={device.ip}
                      device={device}
                      isSelected={selectedDevice?.ip === device.ip}
                      isProbing={isProbing && selectedDevice?.ip === device.ip}
                      onProbe={() => probeDevice(device)}
                    />
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          {/* Probe Results */}
          {setupResult && selectedDevice && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm font-medium flex items-center gap-2">
                  <LuCamera className="size-4" />
                  {selectedDevice.ip} - Probe Results
                </CardTitle>
                <CardDescription>
                  {setupResult.brand?.brand || setupResult.onvif?.device.manufacturer || "Unknown"}{" "}
                  {setupResult.onvif?.device.model || ""}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                {/* Brand Info */}
                {setupResult.brand?.detected && (
                  <div>
                    <h4 className="text-sm font-medium mb-2">Brand Detection</h4>
                    <div className="grid grid-cols-2 gap-2 text-sm">
                      <div>
                        <span className="text-muted-foreground">Brand:</span>{" "}
                        {setupResult.brand.brand}
                      </div>
                      {setupResult.brand.model && (
                        <div>
                          <span className="text-muted-foreground">Model:</span>{" "}
                          {setupResult.brand.model}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Streams */}
                {setupResult.streams.length > 0 && (
                  <div>
                    <h4 className="text-sm font-medium mb-2">
                      Available Streams ({setupResult.streams.length})
                    </h4>
                    <div className="space-y-2">
                      {setupResult.streams.map((stream, idx) => (
                        <div
                          key={idx}
                          className="flex items-center gap-4 p-2 rounded bg-secondary/50"
                        >
                          {stream.thumbnail_b64 && (
                            <img
                              src={`data:image/jpeg;base64,${stream.thumbnail_b64}`}
                              alt="Stream preview"
                              className="w-24 h-auto rounded"
                            />
                          )}
                          <div className="flex-1 text-sm">
                            <div className="font-medium">{stream.video.resolution}</div>
                            <div className="text-muted-foreground">
                              {stream.video.codec?.toUpperCase()} @ {stream.video.fps} FPS
                              {stream.audio && ` + ${stream.audio.codec?.toUpperCase()}`}
                            </div>
                            <div className="text-xs text-muted-foreground truncate">
                              {stream.url}
                            </div>
                          </div>
                          {stream.latency_ms && (
                            <div className="text-xs text-muted-foreground">
                              {stream.latency_ms}ms
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* PTZ Info */}
                {setupResult.onvif?.ptz.supported && (
                  <div>
                    <h4 className="text-sm font-medium mb-2">PTZ Capabilities</h4>
                    <div className="flex flex-wrap gap-2">
                      {setupResult.onvif.ptz.continuous_pan_tilt && (
                        <span className="px-2 py-1 text-xs rounded bg-green-500/20 text-green-600">
                          Pan/Tilt
                        </span>
                      )}
                      {setupResult.onvif.ptz.continuous_zoom && (
                        <span className="px-2 py-1 text-xs rounded bg-green-500/20 text-green-600">
                          Zoom
                        </span>
                      )}
                      {setupResult.onvif.ptz.presets.length > 0 && (
                        <span className="px-2 py-1 text-xs rounded bg-blue-500/20 text-blue-600">
                          {setupResult.onvif.ptz.presets.length} Presets
                        </span>
                      )}
                    </div>
                  </div>
                )}

                {/* Suggested Config */}
                {setupResult.suggested_config && (
                  <div>
                    <Separator className="my-4" />
                    <h4 className="text-sm font-medium mb-2">Suggested Configuration</h4>
                    <div className="grid grid-cols-2 gap-2 text-sm">
                      <div>
                        <span className="text-muted-foreground">Name:</span>{" "}
                        {setupResult.suggested_config.name}
                      </div>
                      <div>
                        <span className="text-muted-foreground">Detection:</span>{" "}
                        {setupResult.suggested_config.detect_width}x
                        {setupResult.suggested_config.detect_height} @{" "}
                        {setupResult.suggested_config.detect_fps} FPS
                      </div>
                      <div>
                        <span className="text-muted-foreground">ONVIF:</span>{" "}
                        {setupResult.suggested_config.onvif_enabled ? "Enabled" : "Disabled"}
                      </div>
                      <div>
                        <span className="text-muted-foreground">PTZ:</span>{" "}
                        {setupResult.suggested_config.ptz_capable ? "Yes" : "No"}
                      </div>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {/* Empty State */}
          {!isScanning && devices.length === 0 && (
            <div className="text-center py-8 text-muted-foreground">
              <LuRadar className="size-12 mx-auto mb-4 opacity-50" />
              <p>No devices discovered yet.</p>
              <p className="text-sm">Click &quot;Scan Network&quot; to find cameras.</p>
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex justify-end gap-2 pt-4 border-t">
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          {selectedDevice && setupResult?.success && (
            <Button onClick={handleSelectDevice} className="gap-2">
              <LuSettings className="size-4" />
              Use This Camera
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

interface DeviceCardProps {
  device: DiscoveredDevice;
  isSelected: boolean;
  isProbing: boolean;
  onProbe: () => void;
}

function DeviceCard({ device, isSelected, isProbing, onProbe }: DeviceCardProps) {
  return (
    <div
      className={cn(
        "flex items-center justify-between p-3 rounded-lg border",
        isSelected && "border-primary bg-primary/5"
      )}
    >
      <div className="flex items-center gap-3">
        <LuCamera className="size-5 text-muted-foreground" />
        <div>
          <div className="font-medium">{device.ip}</div>
          <div className="text-sm text-muted-foreground">
            {device.manufacturer || "Unknown"} {device.model || ""}
            {device.protocols.length > 0 && (
              <span className="ml-2">
                ({device.protocols.join(", ")})
              </span>
            )}
          </div>
        </div>
      </div>
      <div className="flex items-center gap-2">
        {device.onvif_port && (
          <span className="text-xs px-2 py-1 rounded bg-secondary">
            ONVIF:{device.onvif_port}
          </span>
        )}
        {device.rtsp_port && (
          <span className="text-xs px-2 py-1 rounded bg-secondary">
            RTSP:{device.rtsp_port}
          </span>
        )}
        <Button
          size="sm"
          variant={isSelected ? "default" : "outline"}
          onClick={onProbe}
          disabled={isProbing}
        >
          {isProbing ? (
            <LuRefreshCw className="size-4 animate-spin" />
          ) : (
            "Probe"
          )}
        </Button>
      </div>
    </div>
  );
}
