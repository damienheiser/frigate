import { useCallback, useState } from "react";
import axios from "axios";
import { LuPlay, LuRefreshCw, LuCheck, LuX, LuVideo, LuVolume2 } from "react-icons/lu";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { StreamTestResult } from "@/types/discovery";

interface StreamTesterProps {
  defaultUrl?: string;
  onStreamValidated?: (result: StreamTestResult) => void;
}

export default function StreamTester({
  defaultUrl = "",
  onStreamValidated,
}: StreamTesterProps) {
  const [url, setUrl] = useState(defaultUrl);
  const [isTesting, setIsTesting] = useState(false);
  const [result, setResult] = useState<StreamTestResult | null>(null);

  const testStream = useCallback(async () => {
    if (!url.trim()) {
      toast.error("Please enter a stream URL");
      return;
    }

    setIsTesting(true);
    setResult(null);

    try {
      const response = await axios.post<{ success: boolean } & StreamTestResult>(
        "/config/stream/test",
        {
          url: url.trim(),
          capture_thumbnail: true,
        }
      );

      setResult(response.data);

      if (response.data.success) {
        toast.success("Stream is accessible");
        if (onStreamValidated) {
          onStreamValidated(response.data);
        }
      } else {
        toast.error(response.data.error || "Stream test failed");
      }
    } catch {
      toast.error("Failed to test stream");
    } finally {
      setIsTesting(false);
    }
  }, [url, onStreamValidated]);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium flex items-center gap-2">
          <LuVideo className="size-4" />
          Stream Tester
        </CardTitle>
        <CardDescription>
          Test stream connectivity and view codec information.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* URL Input */}
        <div className="flex gap-2">
          <div className="flex-1">
            <Label htmlFor="stream-url" className="sr-only">
              Stream URL
            </Label>
            <Input
              id="stream-url"
              placeholder="rtsp://user:pass@192.168.1.100:554/stream1"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") testStream();
              }}
              disabled={isTesting}
            />
          </div>
          <Button onClick={testStream} disabled={isTesting || !url.trim()}>
            {isTesting ? (
              <LuRefreshCw className="size-4 animate-spin" />
            ) : (
              <LuPlay className="size-4" />
            )}
          </Button>
        </div>

        {/* Results */}
        {result && (
          <div className="space-y-4">
            {/* Status */}
            <div className="flex items-center gap-2">
              {result.success ? (
                <>
                  <LuCheck className="size-5 text-green-500" />
                  <span className="text-green-500 font-medium">Stream Accessible</span>
                  {result.latency_ms && (
                    <span className="text-muted-foreground text-sm">
                      ({result.latency_ms}ms)
                    </span>
                  )}
                </>
              ) : (
                <>
                  <LuX className="size-5 text-destructive" />
                  <span className="text-destructive font-medium">Stream Failed</span>
                  {result.error && (
                    <span className="text-muted-foreground text-sm">
                      - {result.error}
                    </span>
                  )}
                </>
              )}
            </div>

            {/* Thumbnail */}
            {result.thumbnail_b64 && (
              <div className="relative">
                <img
                  src={`data:image/jpeg;base64,${result.thumbnail_b64}`}
                  alt="Stream preview"
                  className="w-full max-w-md rounded-lg border"
                />
                <div className="absolute bottom-2 right-2 flex gap-1">
                  {result.video.resolution && (
                    <span className="px-2 py-1 text-xs rounded bg-black/70 text-white">
                      {result.video.resolution}
                    </span>
                  )}
                </div>
              </div>
            )}

            {/* Video Info */}
            {result.success && result.video && (
              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-2">
                  <h4 className="text-sm font-medium flex items-center gap-2">
                    <LuVideo className="size-4" />
                    Video
                  </h4>
                  <div className="text-sm space-y-1">
                    {result.video.codec && (
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">Codec:</span>
                        <span className="font-mono">
                          {result.video.codec.toUpperCase()}
                          {result.video.profile && ` (${result.video.profile})`}
                        </span>
                      </div>
                    )}
                    {result.video.resolution && (
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">Resolution:</span>
                        <span className="font-mono">{result.video.resolution}</span>
                      </div>
                    )}
                    {result.video.fps && (
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">Frame Rate:</span>
                        <span className="font-mono">
                          {Math.round(result.video.fps * 100) / 100} FPS
                        </span>
                      </div>
                    )}
                    {result.video.bitrate && (
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">Bitrate:</span>
                        <span className="font-mono">
                          {Math.round(result.video.bitrate / 1000)} kbps
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Audio Info */}
                {result.audio && (
                  <div className="space-y-2">
                    <h4 className="text-sm font-medium flex items-center gap-2">
                      <LuVolume2 className="size-4" />
                      Audio
                    </h4>
                    <div className="text-sm space-y-1">
                      {result.audio.codec && (
                        <div className="flex justify-between">
                          <span className="text-muted-foreground">Codec:</span>
                          <span className="font-mono">
                            {result.audio.codec.toUpperCase()}
                          </span>
                        </div>
                      )}
                      {result.audio.channels && (
                        <div className="flex justify-between">
                          <span className="text-muted-foreground">Channels:</span>
                          <span className="font-mono">{result.audio.channels}</span>
                        </div>
                      )}
                      {result.audio.sample_rate && (
                        <div className="flex justify-between">
                          <span className="text-muted-foreground">Sample Rate:</span>
                          <span className="font-mono">
                            {result.audio.sample_rate} Hz
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
