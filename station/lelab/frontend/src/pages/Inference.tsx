import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ArrowLeft, Loader2, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  InferenceStatus,
  getInferenceStatus,
  heartbeatInference,
  confirmSupervisedAction,
  stopInference,
} from "@/lib/inferenceApi";

const POLL_MS = 1000;

function formatTime(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(s / 60);
  const secs = s % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

const Inference: React.FC = () => {
  const navigate = useNavigate();
  const { state } = useLocation();
  const runId: string | undefined = state?.plukplayRunId;
  const { baseUrl, fetchWithHeaders } = useApi();
  const { toast } = useToast();
  const [status, setStatus] = useState<InferenceStatus | null>(null);
  const [showStopConfirm, setShowStopConfirm] = useState(false);
  const [approving, setApproving] = useState(false);
  const navigatedAwayRef = useRef(false);
  const [cameraArea, setCameraArea] = useState({ w: 0, h: 0 });
  const cameraAreaObserver = useRef<ResizeObserver | null>(null);
  const cameraAreaRef = useCallback((node: HTMLDivElement | null) => {
    cameraAreaObserver.current?.disconnect();
    cameraAreaObserver.current = null;
    if (node) {
      const observer = new ResizeObserver((entries) => {
        const rect = entries[0].contentRect;
        setCameraArea({ w: rect.width, h: rect.height });
      });
      observer.observe(node);
      cameraAreaObserver.current = observer;
    }
  }, []);
  // Independent flag: we may request a stop (safety net) before the run
  // is actually inactive. We must not flip navigatedAwayRef yet — that
  // would block the natural completion path on the next tick.
  const stopRequestedRef = useRef(false);

  useEffect(() => {
    let cancelled = false;
    const stopIfHung = async () => {
      try {
        await stopInference(baseUrl, fetchWithHeaders, runId);
      } catch {
        // The next status poll will surface the failure if it persists.
      }
    };
    const tick = async () => {
      try {
        const next = await (runId ? heartbeatInference(baseUrl, fetchWithHeaders, runId)
                                  : getInferenceStatus(baseUrl, fetchWithHeaders));
        if (cancelled) return;
        setStatus(next);
        // Auto-bounce home once the run is done.
        if (!next.inference_active && !navigatedAwayRef.current) {
          navigatedAwayRef.current = true;
          if (next.exited || runId) {
            toast({
              title: next.exit_code === 0 ? "Inference finished" : "Inference stopped",
              description:
                next.exit_code === 0
                  ? (next.qualification === "unscored" ? `Supervised M6 route completed. Pick unscored. Log: ${next.log_path}` : `Run completed. Log: ${next.log_path}`)
                  : `${next.error ?? `Exit code ${next.exit_code}`}. Log: ${next.log_path}`,
              variant: next.exit_code === 0 ? "default" : "destructive",
            });
          }
          navigate("/");
          return;
        }
        // Safety net: only fire after the rollout *main loop* has actually
        // started (lerobot honours --duration there). Setup time — policy
        // load, snapshot_download, bus connect, camera connect — can take
        // 10–30s and must NOT count against the user's configured duration.
        if (
          next.inference_active &&
          next.rollout_started_at != null &&
          next.duration_s != null &&
          next.duration_s > 0 &&
          next.rollout_elapsed_s > next.duration_s + 10 &&
          !stopRequestedRef.current
        ) {
          stopRequestedRef.current = true;
          toast({
            title: "Inference seems hung",
            description: `Rollout past duration by ${Math.round(
              next.rollout_elapsed_s - next.duration_s,
            )}s. Stopping.`,
            variant: "destructive",
          });
          stopIfHung();
        }
      } catch (e) {
        if (!cancelled) {
          toast({
            title: "Lost connection to backend",
            description: e instanceof Error ? e.message : String(e),
            variant: "destructive",
          });
        }
      }
    };
    tick();
    const id = setInterval(tick, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [baseUrl, fetchWithHeaders, navigate, runId, state?.supervised, toast]);

  const handleStop = async () => {
    setShowStopConfirm(false);
    try {
      await stopInference(baseUrl, fetchWithHeaders, runId);
      // Status poll will catch the inactive state and navigate home.
    } catch (e) {
      toast({
        title: "Stop failed",
        description: e instanceof Error ? e.message : String(e),
        variant: "destructive",
      });
    }
  };

  const cameras = status?.cameras ?? [];
  const hasCameras = cameras.length > 0;
  const cameraWindow = useMemo(() => {
    const { w, h } = cameraArea;
    if (!cameras.length || w <= 0 || h <= 0) {
      return { width: 0, height: 0 };
    }

    const aspect = 4 / 3;
    const gap = 12;
    let best = { width: 0, height: 0, area: -1 };
    for (let cols = 1; cols <= cameras.length; cols++) {
      const rows = Math.ceil(cameras.length / cols);
      const cellWidth = (w - gap * (cols - 1)) / cols;
      const cellHeight = (h - gap * (rows - 1)) / rows;
      if (cellWidth <= 0 || cellHeight <= 0) continue;
      const width = Math.min(cellWidth, cellHeight * aspect);
      const height = width / aspect;
      const area = width * height;
      if (area > best.area) best = { width, height, area };
    }
    return {
      width: Math.floor(best.width),
      height: Math.floor(best.height),
    };
  }, [cameraArea, cameras.length]);

  if (!status) {
    return (
      <div className="min-h-screen bg-black text-white flex items-center justify-center">
        <Loader2 className="w-6 h-6 animate-spin mr-3" /> Connecting to inference…
      </div>
    );
  }

  const setupElapsed = status.elapsed_s ?? 0;
  const rolloutElapsed = status.rollout_elapsed_s ?? 0;
  const duration = status.duration_s ?? 0;
  const isSettingUp = status.inference_active && status.rollout_started_at == null;
  const isRunning = status.inference_active && status.rollout_started_at != null;
  // When setting up: progress is uncertain — show a soft pulsing bar.
  // When rolling out: progress is rolloutElapsed / duration.
  const pct =
    isRunning && duration > 0
      ? Math.min(100, (rolloutElapsed / duration) * 100)
      : 0;
  const pillLabel = isSettingUp
    ? "SETTING UP"
    : isRunning
    ? "RUNNING"
    : "FINISHED";
  const timerSeconds = isRunning ? rolloutElapsed : setupElapsed;

  return (
    <div className="h-screen bg-black text-white p-6 flex flex-col overflow-hidden">
      <div className="max-w-7xl w-full mx-auto flex-1 min-h-0 flex flex-col">
        <div className="mb-3 flex-shrink-0">
          <Button
            onClick={() => navigate("/")}
            variant="outline"
            className="border-gray-500 hover:border-gray-200 text-gray-300 hover:text-white"
          >
            <ArrowLeft className="w-4 h-4 mr-2" />
            Back to Home
          </Button>
        </div>

        <div className="bg-gray-900 rounded-lg border border-gray-700 p-6 flex-1 min-h-0 flex flex-col justify-center">
          <div className="flex justify-end items-center gap-4 mb-3 flex-shrink-0 text-sm text-gray-400">
            <span className="truncate">
              Policy <span className="text-white font-semibold">{status.policy_ref ?? "(unknown)"}</span>
            </span>
          </div>

          <div className="text-center mb-3 flex-shrink-0">
            <div
              className={`inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-bold tracking-widest ${
                isSettingUp
                  ? "bg-amber-500/15 text-amber-300"
                  : "bg-green-500/15 text-green-300"
              }`}
            >
              <span
                className={`w-2 h-2 rounded-full ${
                  isSettingUp ? "bg-amber-500" : "bg-green-500"
                } animate-pulse`}
              />
              {pillLabel}
            </div>
          </div>

          {hasCameras && (
            <div
              ref={cameraAreaRef}
              className="flex-1 min-h-0 flex flex-wrap gap-3 justify-center content-center overflow-hidden mb-3"
            >
              {cameras.map((key) => (
                <div
                  key={key}
                  style={
                    cameraWindow.width > 0 && cameraWindow.height > 0
                      ? {
                          width: cameraWindow.width,
                          height: cameraWindow.height,
                        }
                      : undefined
                  }
                  className="relative w-full max-w-3xl aspect-[4/3] bg-gray-900 rounded-lg border border-gray-700 overflow-hidden flex items-center justify-center"
                >
                  <img
                    src={`/inference-camera-feed/${encodeURIComponent(key)}`}
                    alt={`${key} live feed`}
                    className="w-full h-full object-cover"
                  />
                  <span className="absolute bottom-2 left-2 px-2 py-0.5 rounded bg-black/60 text-sm text-gray-200">
                    {key.split(".").pop()}
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="text-center mb-3 flex-shrink-0">
            <div
              className={`text-7xl font-mono font-bold leading-none ${
                isSettingUp ? "text-amber-400" : "text-green-400"
              }`}
            >
              {formatTime(timerSeconds)}
            </div>
            <div className="text-sm text-gray-500 mt-2">
              {isSettingUp
                ? "Loading policy & connecting hardware…"
                : `/ ${formatTime(duration)}`}
            </div>
          </div>

          <div className="w-full bg-gray-800 rounded-full h-1.5 mb-4 flex-shrink-0">
            <div
              className={`h-1.5 rounded-full transition-all duration-500 ${
                isSettingUp
                  ? "bg-amber-500/40 animate-pulse w-full"
                  : "bg-green-500"
              }`}
              style={isSettingUp ? undefined : { width: `${pct}%` }}
            />
          </div>

          {runId && status.awaiting_operator && (
            <Button className="mb-3 h-auto whitespace-normal py-4" disabled={approving}
              onClick={async () => {
                const gate = status.awaiting_operator;
                if (!gate) return;
                setApproving(true);
                try {
                  await confirmSupervisedAction(baseUrl, fetchWithHeaders, runId, gate);
                  setStatus((s) => s && s.awaiting_operator === gate ? { ...s, awaiting_operator: null } : s);
                } catch (error) {
                  toast({ title: "Couldn’t authorize " + gate, description: error instanceof Error ? error.message : String(error), variant: "destructive" });
                } finally {
                  setApproving(false);
                }
              }}>
              {status.awaiting_operator === "lift" ? "Continue with lift" : "Apple over red basket · release"}
            </Button>
          )}
          <Button
            onClick={() => runId && (status.plukplay_mode === "supervised" || state?.supervised) ? void handleStop() : setShowStopConfirm(true)}
            disabled={!status.inference_active}
            className="w-full flex-shrink-0 bg-red-500 hover:bg-red-600 text-white font-semibold py-6 text-lg disabled:opacity-50"
          >
            <Square className="w-5 h-5 mr-2" />
            Stop
          </Button>
        </div>
      </div>

      <AlertDialog open={showStopConfirm} onOpenChange={setShowStopConfirm}>
        <AlertDialogContent className="bg-gray-900 border-gray-700 text-white">
          <AlertDialogHeader>
            <AlertDialogTitle>Stop inference?</AlertDialogTitle>
            <AlertDialogDescription className="text-gray-400">
              The follower will hold its current pose. You can launch another
              run from the job tile.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="bg-gray-800 border-gray-700 text-white hover:bg-gray-700">
              Keep running
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={handleStop}
              className="bg-red-500 hover:bg-red-600 text-white"
            >
              Stop
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

export default Inference;
