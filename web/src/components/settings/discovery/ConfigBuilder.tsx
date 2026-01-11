import { useCallback, useState } from "react";
import axios from "axios";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { LuCopy, LuCheck, LuSettings, LuFileCode } from "react-icons/lu";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import { GeneratedConfig, FullSetupResult } from "@/types/discovery";

const configSchema = z.object({
  name: z
    .string()
    .min(1, "Camera name is required")
    .regex(
      /^[a-zA-Z][a-zA-Z0-9_]*$/,
      "Name must start with a letter and contain only alphanumeric characters and underscores"
    ),
  ip: z.string().min(1, "IP address is required"),
  mainStreamPath: z.string().min(1, "Main stream path is required"),
  subStreamPath: z.string().optional(),
  rtspPort: z.coerce.number().int().min(1).max(65535).default(554),
  username: z.string().default(""),
  password: z.string().default(""),
  onvifEnabled: z.boolean().default(false),
  onvifPort: z.coerce.number().int().min(1).max(65535).default(8000),
  onvifUsername: z.string().default(""),
  onvifPassword: z.string().default(""),
  detectWidth: z.coerce.number().int().min(320).max(3840).default(1280),
  detectHeight: z.coerce.number().int().min(240).max(2160).default(720),
  detectFps: z.coerce.number().int().min(1).max(30).default(5),
  recordEnabled: z.boolean().default(true),
  snapshotsEnabled: z.boolean().default(true),
});

type ConfigFormValues = z.infer<typeof configSchema>;

interface ConfigBuilderProps {
  initialValues?: Partial<ConfigFormValues>;
  setupResult?: FullSetupResult;
  onConfigGenerated?: (config: GeneratedConfig) => void;
}

export default function ConfigBuilder({
  initialValues,
  setupResult,
  onConfigGenerated,
}: ConfigBuilderProps) {
  const [generatedYaml, setGeneratedYaml] = useState<string>("");
  const [isGenerating, setIsGenerating] = useState(false);
  const [copied, setCopied] = useState(false);

  // Build default values from setup result
  const defaultValues: ConfigFormValues = {
    name: setupResult?.suggested_config?.name || initialValues?.name || "",
    ip: setupResult?.ip || initialValues?.ip || "",
    mainStreamPath:
      setupResult?.suggested_config?.main_stream_path ||
      initialValues?.mainStreamPath ||
      "/Streaming/Channels/101",
    subStreamPath:
      setupResult?.suggested_config?.sub_stream_path ||
      initialValues?.subStreamPath ||
      "",
    rtspPort: setupResult?.suggested_config?.rtsp_port || initialValues?.rtspPort || 554,
    username: initialValues?.username || "",
    password: initialValues?.password || "",
    onvifEnabled:
      setupResult?.suggested_config?.onvif_enabled ||
      initialValues?.onvifEnabled ||
      false,
    onvifPort:
      setupResult?.suggested_config?.onvif_port || initialValues?.onvifPort || 8000,
    onvifUsername: initialValues?.onvifUsername || "",
    onvifPassword: initialValues?.onvifPassword || "",
    detectWidth:
      setupResult?.suggested_config?.detect_width || initialValues?.detectWidth || 1280,
    detectHeight:
      setupResult?.suggested_config?.detect_height || initialValues?.detectHeight || 720,
    detectFps:
      setupResult?.suggested_config?.detect_fps || initialValues?.detectFps || 5,
    recordEnabled: initialValues?.recordEnabled ?? true,
    snapshotsEnabled: initialValues?.snapshotsEnabled ?? true,
  };

  const form = useForm<ConfigFormValues>({
    resolver: zodResolver(configSchema),
    defaultValues,
  });

  const generateConfig = useCallback(
    async (values: ConfigFormValues) => {
      setIsGenerating(true);

      try {
        const response = await axios.post<GeneratedConfig>(
          "/config/cameras/generate",
          {
            name: values.name,
            ip: values.ip,
            main_stream_path: values.mainStreamPath,
            sub_stream_path: values.subStreamPath || null,
            rtsp_port: values.rtspPort,
            username: values.username,
            password: values.password,
            onvif_enabled: values.onvifEnabled,
            onvif_port: values.onvifPort,
            onvif_username: values.onvifUsername,
            onvif_password: values.onvifPassword,
            detect_width: values.detectWidth,
            detect_height: values.detectHeight,
            detect_fps: values.detectFps,
            record_enabled: values.recordEnabled,
            snapshots_enabled: values.snapshotsEnabled,
          }
        );

        if (response.data.success) {
          setGeneratedYaml(response.data.yaml);
          toast.success("Configuration generated");
          if (onConfigGenerated) {
            onConfigGenerated(response.data);
          }
        } else {
          toast.error("Failed to generate configuration");
        }
      } catch {
        toast.error("Failed to generate configuration");
      } finally {
        setIsGenerating(false);
      }
    },
    [onConfigGenerated]
  );

  const copyToClipboard = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(generatedYaml);
      setCopied(true);
      toast.success("Copied to clipboard");
      setTimeout(() => setCopied(false), 2000);
    } catch {
      toast.error("Failed to copy to clipboard");
    }
  }, [generatedYaml]);

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <LuSettings className="size-4" />
            Camera Configuration
          </CardTitle>
          <CardDescription>
            Configure your camera settings and generate Frigate YAML configuration.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Form {...form}>
            <form onSubmit={form.handleSubmit(generateConfig)} className="space-y-6">
              {/* Basic Info */}
              <div className="grid grid-cols-2 gap-4">
                <FormField
                  control={form.control}
                  name="name"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Camera Name</FormLabel>
                      <FormControl>
                        <Input placeholder="front_door" {...field} />
                      </FormControl>
                      <FormDescription>
                        Unique identifier (no spaces)
                      </FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="ip"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>IP Address</FormLabel>
                      <FormControl>
                        <Input placeholder="192.168.1.100" {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>

              <Separator />

              {/* Stream Settings */}
              <div className="space-y-4">
                <h4 className="text-sm font-medium">Stream Settings</h4>
                <div className="grid grid-cols-2 gap-4">
                  <FormField
                    control={form.control}
                    name="mainStreamPath"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Main Stream Path</FormLabel>
                        <FormControl>
                          <Input placeholder="/Streaming/Channels/101" {...field} />
                        </FormControl>
                        <FormDescription>High quality stream for recording</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="subStreamPath"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Sub Stream Path (optional)</FormLabel>
                        <FormControl>
                          <Input placeholder="/Streaming/Channels/102" {...field} />
                        </FormControl>
                        <FormDescription>Lower quality stream for detection</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
                <div className="grid grid-cols-3 gap-4">
                  <FormField
                    control={form.control}
                    name="rtspPort"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>RTSP Port</FormLabel>
                        <FormControl>
                          <Input type="number" {...field} />
                        </FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="username"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Username</FormLabel>
                        <FormControl>
                          <Input placeholder="admin" {...field} />
                        </FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="password"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Password</FormLabel>
                        <FormControl>
                          <Input type="password" {...field} />
                        </FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
              </div>

              <Separator />

              {/* Detection Settings */}
              <div className="space-y-4">
                <h4 className="text-sm font-medium">Detection Settings</h4>
                <div className="grid grid-cols-3 gap-4">
                  <FormField
                    control={form.control}
                    name="detectWidth"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Width</FormLabel>
                        <Select
                          onValueChange={(v) => {
                            const [w, h] = v.split("x").map(Number);
                            field.onChange(w);
                            form.setValue("detectHeight", h);
                          }}
                          value={`${field.value}x${form.watch("detectHeight")}`}
                        >
                          <FormControl>
                            <SelectTrigger>
                              <SelectValue />
                            </SelectTrigger>
                          </FormControl>
                          <SelectContent>
                            <SelectItem value="1920x1080">1920x1080 (1080p)</SelectItem>
                            <SelectItem value="1280x720">1280x720 (720p)</SelectItem>
                            <SelectItem value="640x480">640x480 (480p)</SelectItem>
                            <SelectItem value="640x360">640x360 (360p)</SelectItem>
                          </SelectContent>
                        </Select>
                        <FormDescription>Detection resolution</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="detectFps"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>FPS</FormLabel>
                        <Select
                          onValueChange={(v) => field.onChange(parseInt(v))}
                          value={String(field.value)}
                        >
                          <FormControl>
                            <SelectTrigger>
                              <SelectValue />
                            </SelectTrigger>
                          </FormControl>
                          <SelectContent>
                            <SelectItem value="5">5 FPS (Recommended)</SelectItem>
                            <SelectItem value="10">10 FPS</SelectItem>
                            <SelectItem value="15">15 FPS</SelectItem>
                          </SelectContent>
                        </Select>
                        <FormDescription>Detection frame rate</FormDescription>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
              </div>

              <Separator />

              {/* ONVIF Settings */}
              <div className="space-y-4">
                <FormField
                  control={form.control}
                  name="onvifEnabled"
                  render={({ field }) => (
                    <FormItem className="flex items-center justify-between rounded-lg border p-3">
                      <div className="space-y-0.5">
                        <FormLabel>Enable ONVIF</FormLabel>
                        <FormDescription>
                          Enable PTZ control via ONVIF
                        </FormDescription>
                      </div>
                      <FormControl>
                        <Switch
                          checked={field.value}
                          onCheckedChange={field.onChange}
                        />
                      </FormControl>
                    </FormItem>
                  )}
                />

                {form.watch("onvifEnabled") && (
                  <div className="grid grid-cols-3 gap-4">
                    <FormField
                      control={form.control}
                      name="onvifPort"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>ONVIF Port</FormLabel>
                          <FormControl>
                            <Input type="number" {...field} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="onvifUsername"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>ONVIF Username</FormLabel>
                          <FormControl>
                            <Input placeholder="admin" {...field} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <FormField
                      control={form.control}
                      name="onvifPassword"
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel>ONVIF Password</FormLabel>
                          <FormControl>
                            <Input type="password" {...field} />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                  </div>
                )}
              </div>

              <Separator />

              {/* Recording & Snapshots */}
              <div className="flex gap-6">
                <FormField
                  control={form.control}
                  name="recordEnabled"
                  render={({ field }) => (
                    <FormItem className="flex items-center gap-2">
                      <FormControl>
                        <Switch
                          checked={field.value}
                          onCheckedChange={field.onChange}
                        />
                      </FormControl>
                      <FormLabel className="!mt-0">Enable Recording</FormLabel>
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="snapshotsEnabled"
                  render={({ field }) => (
                    <FormItem className="flex items-center gap-2">
                      <FormControl>
                        <Switch
                          checked={field.value}
                          onCheckedChange={field.onChange}
                        />
                      </FormControl>
                      <FormLabel className="!mt-0">Enable Snapshots</FormLabel>
                    </FormItem>
                  )}
                />
              </div>

              <Button type="submit" disabled={isGenerating} className="w-full">
                {isGenerating ? "Generating..." : "Generate Configuration"}
              </Button>
            </form>
          </Form>
        </CardContent>
      </Card>

      {/* Generated YAML */}
      {generatedYaml && (
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="text-sm font-medium flex items-center gap-2">
                <LuFileCode className="size-4" />
                Generated Configuration
              </CardTitle>
              <Button variant="outline" size="sm" onClick={copyToClipboard}>
                {copied ? (
                  <LuCheck className="size-4 text-green-500" />
                ) : (
                  <LuCopy className="size-4" />
                )}
              </Button>
            </div>
            <CardDescription>
              Copy this YAML to your Frigate configuration file.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Textarea
              value={generatedYaml}
              readOnly
              className="font-mono text-sm min-h-[300px]"
            />
          </CardContent>
        </Card>
      )}
    </div>
  );
}
