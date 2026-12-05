import React, { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { Button } from "@/components/ui/button";
import MechArmControls, { Kbd, Panel, type MechArmCommand } from "@/components/control/MechArmControls";
import MechArmControlModeSwitch, {
  type MechArmControlMode,
} from "@/components/control/MechArmControlModeSwitch";
import { keyLabel, useMechArmKeymap } from "@/lib/mecharmKeymap";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useToast } from "@/hooks/use-toast";
import {
  ArrowLeft,
  MoreHorizontal,
  RotateCcw,
  Square,
  SkipForward,
  Pause,
  Play,
  Volume2,
  VolumeX,
  Video,
  Clapperboard,
  Hand,
} from "lucide-react";
import {
  getMuted,
  setMuted as persistMuted,
  playRecordingStartCue,
  playResetStartCue,
  playAutoAdvanceWarning,
} from "@/lib/recordingAudio";
import { useApi } from "@/contexts/ApiContext";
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

interface RecordingConfig {
  robot_type?: "so101" | "mecharm270";
  leader_port: string;
  follower_port: string;
  leader_config: string;
  follower_config: string;
  dataset_repo_id: string;
  single_task: string;
  num_episodes: number;
  episode_time_s: number;
  reset_time_s: number;
  fps: number;
  video: boolean;
  push_to_hub: boolean;
  resume: boolean;
  streaming_encoding: boolean;
  mecharm_control_mode?: MechArmControlMode;
}

type Phase = "preparing" | "recording" | "resetting" | "paused" | "completed";

interface BackendStatus {
  recording_active: boolean;
  recording_paused: boolean;
  current_phase: string;
  current_episode?: number;
  total_episodes?: number;
  saved_episodes?: number;
  phase_elapsed_seconds?: number;
  phase_time_limit_s?: number;
  session_elapsed_seconds?: number;
  session_ended?: boolean;
  dataset_repo_id?: string;
  error?: string;
  cameras?: string[]; // Names of the cameras configured for this session
  pump_commanded?: boolean | null;
  control_error?: string | null;
  observation?: Record<string, number>; // MechArm measured joints / pump
  step_scale?: number | null;
  control_mode?: MechArmControlMode;
  servos_released?: boolean;
  available_controls: {
    stop_recording: boolean;
    exit_early: boolean;
    rerecord_episode: boolean;
    pause_recording: boolean;
    resume_recording: boolean;
  };
}

const Recording = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const { toast } = useToast();
  const { baseUrl, wsBaseUrl, fetchWithHeaders } = useApi();

  // Get recording config from navigation state
  const recordingConfig = location.state?.recordingConfig as RecordingConfig;

  // Backend status state - this is the single source of truth
  const [backendStatus, setBackendStatus] = useState<BackendStatus | null>(
    null
  );
  const [recordingSessionStarted, setRecordingSessionStarted] = useState(false);

  const [optimisticPhase, setOptimisticPhase] = useState<Phase | null>(null);
  const [showStopConfirm, setShowStopConfirm] = useState(false);
  const [muted, setMutedState] = useState<boolean>(() => getMuted());
  const prevRealPhaseRef = useRef<Phase | null>(null);
  // Bumps on each re-record so the auto-advance warning re-fires for the same episode number.
  const [rerecordTick, setRerecordTick] = useState(0);
  const warningFiredForPhaseRef = useRef<{ phase: Phase | null; episode: number | null; tick: number }>({ phase: null, episode: null, tick: 0 });
  // Guards against React StrictMode double-invocation of the start effect.
  const startInitiatedRef = useRef(false);
  const controlTokenRef = useRef("");
  const [commandError, setCommandError] = useState<string | null>(null);
  const keymap = useMechArmKeymap();
  const moveKeys = (["w", "a", "s", "d", "q", "e"] as const).map((c) => keyLabel(keymap[c])).join(" ");

  // --- Camera preview layout -------------------------------------------------
  // Aspect ratio (width / height) of the configured cameras, used to size the
  // preview windows without letterboxing. Falls back to 4:3 if unknown.
  const cameraAspect = useMemo(() => {
    const cams = (recordingConfig as unknown as { cameras?: unknown })?.cameras;
    const list = Array.isArray(cams)
      ? cams
      : cams && typeof cams === "object"
      ? Object.values(cams as Record<string, unknown>)
      : [];
    const first = list[0] as { width?: number; height?: number } | undefined;
    if (first?.width && first?.height) return first.width / first.height;
    return 4 / 3;
  }, [recordingConfig]);

  const toggleMute = useCallback(() => {
    setMutedState((prev) => {
      const next = !prev;
      persistMuted(next);
      return next;
    });
  }, []);

  // Redirect if no config provided
  useEffect(() => {
    if (!recordingConfig) {
      toast({
        title: "No Configuration",
        description: "Please start recording from the main page.",
        variant: "destructive",
      });
      navigate("/");
    }
  }, [recordingConfig, navigate, toast]);

  // Start recording session when component loads. The ref guard prevents
  // React StrictMode (and any future re-renders) from firing /start-recording
  // twice — the second call returns 409 and bounces the user home.
  useEffect(() => {
    if (recordingConfig && !startInitiatedRef.current) {
      startInitiatedRef.current = true;
      startRecordingSession();
    }
    // startRecordingSession is intentionally omitted: re-running this effect
    // on its identity change would re-fire /start-recording.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recordingConfig]);

  // Refs so the poll interval below stays stable and reads the latest values
  // without tearing itself down on every state change.
  const optimisticPhaseRef = useRef(optimisticPhase);
  optimisticPhaseRef.current = optimisticPhase;
  const rerecordTickRef = useRef(rerecordTick);
  rerecordTickRef.current = rerecordTick;

  // Poll backend status continuously to stay in sync
  useEffect(() => {
    if (!recordingSessionStarted) return;

    const pollStatus = async () => {
      try {
        const response = await fetchWithHeaders(
          `${baseUrl}/recording-status`
        );
        if (!response.ok) return;
        const status = await response.json();
        setBackendStatus(status);
        if (recordingConfig.robot_type === "mecharm270" && status.recording_active) {
          const heartbeat = await fetchWithHeaders(`${baseUrl}/mecharm-heartbeat`, {
            method: "POST",
            headers: { "X-MechArm-Token": controlTokenRef.current },
          });
          if (!heartbeat.ok) throw new Error("MechArm control heartbeat failed");
        }

        const currentOptimistic = optimisticPhaseRef.current;
        if (currentOptimistic && status.current_phase === currentOptimistic) {
          setOptimisticPhase(null);
        }

        const real = status.current_phase as Phase;
        const prev = prevRealPhaseRef.current;
        if (prev !== real) {
          if (real === "recording" && prev !== null) {
            playRecordingStartCue();
          } else if (real === "resetting") {
            playResetStartCue();
          }
          prevRealPhaseRef.current = real;
          warningFiredForPhaseRef.current = { phase: null, episode: null, tick: 0 };
        }

        const elapsed = status.phase_elapsed_seconds || 0;
        const limit = status.phase_time_limit_s || 0;
        const inFinalThreeSeconds = limit > 3 && elapsed >= limit - 3;
        const ep = status.current_episode ?? null;
        const tick = rerecordTickRef.current;
        const warned = warningFiredForPhaseRef.current;
        if (
          inFinalThreeSeconds &&
          currentOptimistic === null &&
          (warned.phase !== real ||
            warned.episode !== ep ||
            warned.tick !== tick)
        ) {
          playAutoAdvanceWarning();
          warningFiredForPhaseRef.current = { phase: real, episode: ep, tick };
        }

        if (!status.recording_active && status.session_ended) {
          if (status.error) {
            const hasSavedEpisodes = (status.saved_episodes ?? 0) > 0;
            toast({
              title: hasSavedEpisodes ? "Recording stopped" : "Recording failed — no episodes saved",
              description: status.error,
              variant: "destructive",
              duration: 15000,
            });
            if (!hasSavedEpisodes) {
              navigate("/", { replace: true });
              return;
            }
          }
          const datasetInfo = {
            dataset_repo_id:
              status.dataset_repo_id || recordingConfig.dataset_repo_id,
            single_task: recordingConfig.single_task,
            num_episodes: recordingConfig.num_episodes,
            saved_episodes: status.saved_episodes || 0,
            session_elapsed_seconds: status.session_elapsed_seconds || 0,
          };
          navigate("/upload", { state: { datasetInfo } });
        }
      } catch (error) {
        console.error("Error polling recording status:", error);
      }
    };

    pollStatus();
    // Poll faster for the MechArm so the live model and gauges stay responsive.
    const statusInterval = setInterval(
      pollStatus,
      recordingConfig.robot_type === "mecharm270" ? 500 : 1000
    );
    return () => clearInterval(statusInterval);
  }, [recordingSessionStarted, recordingConfig, navigate, baseUrl, fetchWithHeaders, toast]);

  const formatTime = (seconds: number): string => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins.toString().padStart(2, "0")}:${secs
      .toString()
      .padStart(2, "0")}`;
  };

  const startRecordingSession = async () => {
    try {
      const response = await fetchWithHeaders(`${baseUrl}/start-recording`, {
        method: "POST",
        body: JSON.stringify(recordingConfig),
      });

      const data = await response.json();

      if (response.ok && data.success) {
        controlTokenRef.current = data.control_token ?? "";
        setRecordingSessionStarted(true);
        toast({
          title: "Recording Started",
          description: `Started recording ${recordingConfig.num_episodes} episodes`,
        });
      } else {
        toast({
          title: "Error Starting Recording",
          description: data.detail || data.message || "Failed to start recording session.",
          variant: "destructive",
        });
        navigate("/");
      }
    } catch (error) {
      toast({
        title: "Connection Error",
        description: "Could not connect to the backend server.",
        variant: "destructive",
      });
      navigate("/");
    }
  };

  const handleExitEarly = useCallback(async () => {
    if (!backendStatus?.available_controls.exit_early) return;
    if (optimisticPhase !== null) return;

    const realPhase = backendStatus.current_phase as Phase;
    const next: Phase | null =
      realPhase === "recording" ? "resetting" :
      realPhase === "resetting" ? "recording" : null;

    if (!next) return;

    setOptimisticPhase(next);

    try {
      const response = await fetchWithHeaders(
        `${baseUrl}/recording-exit-early`,
        { method: "POST", headers: { "X-MechArm-Token": controlTokenRef.current } }
      );
      if (!response.ok) {
        const data = await response.json();
        setOptimisticPhase(null);
        toast({
          title: "Error",
          description: data.message,
          variant: "destructive",
        });
      }
    } catch (error) {
      setOptimisticPhase(null);
      toast({
        title: "Connection Error",
        description: "Could not connect to the backend server.",
        variant: "destructive",
      });
    }
  }, [backendStatus, optimisticPhase, baseUrl, fetchWithHeaders, toast]);

  const handleRerecordEpisode = useCallback(async () => {
    if (!backendStatus?.available_controls.rerecord_episode) return;

    try {
      const response = await fetchWithHeaders(
        `${baseUrl}/recording-rerecord-episode`,
        {
          method: "POST",
          headers: { "X-MechArm-Token": controlTokenRef.current },
        }
      );
      const data = await response.json();

      if (response.ok) {
        setRerecordTick((t) => t + 1);
        toast({
          title: "Re-recording Episode",
          description: `Episode ${backendStatus.current_episode} will be re-recorded.`,
        });
      } else {
        toast({
          title: "Error",
          description: data.message,
          variant: "destructive",
        });
      }
    } catch (error) {
      toast({
        title: "Connection Error",
        description: "Could not connect to the backend server.",
        variant: "destructive",
      });
    }
  }, [backendStatus, baseUrl, fetchWithHeaders, toast]);

  const handlePauseRecording = useCallback(async () => {
    if (!backendStatus?.available_controls.pause_recording) return;
    try {
      await fetchWithHeaders(`${baseUrl}/pause-recording`, { method: "POST", headers: { "X-MechArm-Token": controlTokenRef.current } });
      toast({ title: "Recording paused", description: "Current episode saved. Click Resume to continue." });
    } catch {
      toast({ title: "Error", description: "Failed to pause recording.", variant: "destructive" });
    }
  }, [backendStatus, baseUrl, fetchWithHeaders, toast]);

  const handleResumeRecording = useCallback(async () => {
    if (!backendStatus?.available_controls.resume_recording) return;
    try {
      await fetchWithHeaders(`${baseUrl}/resume-recording`, { method: "POST", headers: { "X-MechArm-Token": controlTokenRef.current } });
      toast({ title: "Recording resumed" });
    } catch {
      toast({ title: "Error", description: "Failed to resume recording.", variant: "destructive" });
    }
  }, [backendStatus, baseUrl, fetchWithHeaders, toast]);

  const handleStopRecording = useCallback(async () => {
    if (!backendStatus?.available_controls.stop_recording) return;
    try {
      const response = await fetchWithHeaders(`${baseUrl}/stop-recording`, {
        method: "POST",
        headers: { "X-MechArm-Token": controlTokenRef.current },
      });
      if (!response.ok) throw new Error("Stop request rejected");

      toast({
        title: "Stopping recording",
        description: "Finalizing dataset…",
      });
    } catch (error) {
      toast({
        title: "Error",
        description: "Failed to stop recording.",
        variant: "destructive",
      });
    }
  }, [backendStatus, baseUrl, fetchWithHeaders, toast]);

  const requestStopRecording = useCallback(() => {
    if (!backendStatus?.available_controls.stop_recording) return;
    setShowStopConfirm(true);
  }, [backendStatus]);

  const confirmStopRecording = useCallback(async () => {
    setShowStopConfirm(false);
    await handleStopRecording();
  }, [handleStopRecording]);

  const handlersRef = useRef({
    handleExitEarly,
    handleRerecordEpisode,
    requestStopRecording,
    showStopConfirm,
  });
  useEffect(() => {
    handlersRef.current = {
      handleExitEarly,
      handleRerecordEpisode,
      requestStopRecording,
      showStopConfirm,
    };
  });

  const sessionReady = recordingSessionStarted && backendStatus !== null;
  const mecharmControlsActive =
    recordingConfig?.robot_type === "mecharm270" &&
    backendStatus?.recording_active &&
    (backendStatus.current_phase === "recording" ||
      backendStatus.current_phase === "resetting") &&
    optimisticPhase === null &&
    !showStopConfirm;

  // Requests are not serialised: repeated clicks each queue a step on the server.
  // Rejections show inline in the controls instead of as toasts.
  const sendMechArmCommand = useCallback(async (key: MechArmCommand) => {
    if (!mecharmControlsActive || document.hidden) return;
    try {
      const response = await fetchWithHeaders(`${baseUrl}/mecharm-command`, {
        method: "POST",
        headers: { "X-MechArm-Token": controlTokenRef.current },
        body: JSON.stringify({ key, sent_at: Date.now() / 1000 }),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        setCommandError(data.detail || "Command rejected");
      } else {
        setCommandError(null);
      }
    } catch {
      setCommandError("Cannot reach robot control.");
    }
  }, [mecharmControlsActive, baseUrl, fetchWithHeaders]);

  useEffect(() => {
    if (!sessionReady) return;

    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) {
        return;
      }
      if (e.key === " " || e.code === "Space" || e.key === "ArrowRight") {
        e.preventDefault();
        handlersRef.current.handleExitEarly();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        handlersRef.current.handleRerecordEpisode();
      } else if (e.key === "Escape") {
        if (handlersRef.current.showStopConfirm) return;
        handlersRef.current.requestStopRecording();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [sessionReady]);

  if (!recordingConfig) {
    return (
      <div className="min-h-screen bg-black text-white flex items-center justify-center">
        <div className="text-center">
          <p className="text-lg">No recording configuration found.</p>
          <Button onClick={() => navigate("/")} className="mt-4">
            Return to Home
          </Button>
        </div>
      </div>
    );
  }

  // Show loading state while waiting for backend status
  if (!backendStatus) {
    return (
      <div className="min-h-screen bg-black text-white flex items-center justify-center">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-red-500 mx-auto mb-4"></div>
          <p className="text-lg">Connecting to recording session...</p>
        </div>
      </div>
    );
  }

  const realPhase = backendStatus.current_phase as Phase;
  const currentPhase: Phase = optimisticPhase ?? realPhase;
  const currentEpisode = backendStatus.current_episode ?? 1;
  const totalEpisodes =
    backendStatus.total_episodes ?? recordingConfig.num_episodes;

  const phaseElapsedTime = optimisticPhase
    ? 0
    : backendStatus.phase_elapsed_seconds || 0;
  const phaseTimeLimit =
    currentPhase === "recording"
      ? recordingConfig.episode_time_s
      : currentPhase === "resetting"
      ? recordingConfig.reset_time_s
      : backendStatus.phase_time_limit_s || 0;

  const sessionElapsedTime = backendStatus.session_elapsed_seconds || 0;

  const getStatusText = () => {
    if (currentPhase === "recording") return `RECORDING EPISODE ${currentEpisode}`;
    if (currentPhase === "resetting") return "RESET — GET READY";
    if (currentPhase === "preparing") return "PREPARING SESSION";
    if (currentPhase === "paused") return "⏸ PAUSED — CLICK RESUME TO CONTINUE";
    return "SESSION COMPLETE";
  };

  const phaseColor =
    currentPhase === "recording"
      ? { dot: "bg-red-500", pill: "bg-red-500/15 text-red-300", timer: "text-green-400", bar: "bg-green-500", button: "bg-green-500 hover:bg-green-600" }
      : currentPhase === "resetting"
      ? { dot: "bg-orange-500", pill: "bg-orange-500/15 text-orange-300", timer: "text-orange-400", bar: "bg-orange-500", button: "bg-orange-500 hover:bg-orange-600" }
      : currentPhase === "paused"
      ? { dot: "bg-amber-400", pill: "bg-amber-400/15 text-amber-300", timer: "text-amber-400", bar: "bg-amber-400", button: "bg-amber-500 hover:bg-amber-600" }
      : { dot: "bg-gray-500", pill: "bg-gray-500/15 text-gray-300", timer: "text-gray-400", bar: "bg-gray-500", button: "bg-gray-500" };

  const primaryLabel =
    currentPhase === "recording"
      ? "End Episode"
      : currentPhase === "resetting"
      ? "Start Next Episode"
      : "Advance";

  const PrimaryIcon = currentPhase === "recording" ? SkipForward : Play;

  const isMechArm = recordingConfig.robot_type === "mecharm270";
  const controlMode: MechArmControlMode =
    backendStatus.control_mode ?? recordingConfig.mecharm_control_mode ?? "teleop";
  const cameras = backendStatus.cameras ?? [];
  const camerasLive = currentPhase === "recording" || currentPhase === "resetting";
  const progress = phaseTimeLimit > 0 ? Math.min((phaseElapsedTime / phaseTimeLimit) * 100, 100) : 0;

  // Only rendered when the session has cameras configured.
  const cameraPanel =
    cameras.length > 0 && currentPhase !== "completed" ? (
      <Panel
        title={cameras.length > 1 ? "Cameras" : "Camera"}
        icon={<Video className="h-4 w-4" />}
        aside={
          <span className="flex items-center gap-1.5 text-xs text-gray-500">
            <span className={`h-2 w-2 rounded-full ${camerasLive ? "animate-pulse bg-red-500" : "bg-gray-600"}`} />
            {camerasLive ? "live" : "getting ready"}
          </span>
        }
      >
        <div className={`grid gap-3 ${cameras.length > 1 ? "sm:grid-cols-2" : ""}`}>
          {cameras.map((name) => (
            <CameraFeed
              key={name}
              baseUrl={baseUrl}
              name={name}
              live={camerasLive}
              aspect={cameraAspect}
            />
          ))}
        </div>
      </Panel>
    ) : null;

  const handGuiding = isMechArm && controlMode === "hand";
  const controlModePanel = isMechArm ? (
    <Panel
      title="Control mode"
      icon={<Hand className="h-4 w-4" />}
      aside={
        handGuiding ? (
          <span className="rounded-full bg-amber-400/15 px-2 py-0.5 text-xs font-medium text-amber-300">
            servos released
          </span>
        ) : undefined
      }
    >
      <MechArmControlModeSwitch
        value={controlMode}
        onChange={(mode) => void sendMechArmCommand(mode === "hand" ? "mode-hand" : "mode-teleop")}
        disabled={!mecharmControlsActive}
        confirmHand
      />
      {!mecharmControlsActive && currentPhase !== "completed" && (
        <p className="mt-2 text-xs text-gray-500">The mode can be switched while recording or resetting.</p>
      )}
    </Panel>
  ) : null;

  return (
    <div className="min-h-screen bg-black text-white">
      <header className="sticky top-0 z-20 border-b border-gray-800 bg-black/80 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex min-w-0 items-center gap-3">
            <Button
              variant="ghost"
              size="icon"
              onClick={isMechArm ? requestStopRecording : () => navigate("/")}
              aria-label="Back to home"
              className="h-9 w-9 shrink-0 text-gray-400 hover:bg-gray-800 hover:text-white"
            >
              <ArrowLeft className="h-5 w-5" />
            </Button>
            <Clapperboard className="h-6 w-6 shrink-0 text-red-400" />
            <div className="min-w-0">
              <h1 className="text-lg font-semibold leading-tight">
                Recording {isMechArm ? "· MechArm270 M5" : "dataset"}
              </h1>
              <p className="truncate text-xs text-gray-400" title={backendStatus.dataset_repo_id || recordingConfig.dataset_repo_id}>
                {backendStatus.dataset_repo_id || recordingConfig.dataset_repo_id}
              </p>
            </div>
            <span
              role="status"
              aria-live="polite"
              className={`ml-2 inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-bold tracking-widest ${phaseColor.pill}`}
            >
              <span className={`h-2 w-2 rounded-full ${phaseColor.dot} ${currentPhase !== "completed" ? "animate-pulse" : ""}`} />
              {getStatusText()}
            </span>
          </div>
          <div className="flex items-center gap-2 text-sm text-gray-400">
            <span className="hidden sm:inline" aria-label={`Episode ${currentEpisode} of ${totalEpisodes}`}>
              Episode <span className="font-semibold text-white">{currentEpisode}</span> / {totalEpisodes}
            </span>
            <span className="hidden font-mono sm:inline" aria-label={`Total session time ${formatTime(sessionElapsedTime)}`}>
              {formatTime(sessionElapsedTime)}
            </span>
            <Button
              variant="ghost"
              size="icon"
              onClick={toggleMute}
              aria-label={muted ? "Unmute" : "Mute"}
              className="h-8 w-8 text-gray-400 hover:bg-gray-800 hover:text-white"
            >
              {muted ? <VolumeX className="h-5 w-5" /> : <Volume2 className="h-5 w-5" />}
            </Button>
            {backendStatus.available_controls.pause_recording && (
              <Button
                variant="ghost"
                size="icon"
                onClick={handlePauseRecording}
                aria-label="Pause recording"
                className="h-8 w-8 text-amber-400 hover:bg-gray-800 hover:text-amber-300"
                title="Pause recording (saves current episode)"
              >
                <Pause className="h-5 w-5" />
              </Button>
            )}
            {backendStatus.available_controls.resume_recording && (
              <Button
                variant="ghost"
                size="icon"
                onClick={handleResumeRecording}
                aria-label="Resume recording"
                className="h-8 w-8 text-green-400 hover:bg-gray-800 hover:text-green-300"
                title="Resume recording"
              >
                <Play className="h-5 w-5" />
              </Button>
            )}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 text-gray-400 hover:bg-gray-800 hover:text-white"
                  aria-label="More actions"
                >
                  <MoreHorizontal className="h-5 w-5" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent
                align="end"
                onCloseAutoFocus={(e) => e.preventDefault()}
                className="border-gray-700 bg-gray-900 text-white"
              >
                <DropdownMenuItem
                  onClick={handleRerecordEpisode}
                  disabled={!backendStatus.available_controls.rerecord_episode}
                  className="focus:bg-gray-800 focus:text-white"
                >
                  <RotateCcw className="mr-2 h-4 w-4" />
                  Re-record episode
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <Button
              variant="destructive"
              onClick={requestStopRecording}
              disabled={!backendStatus.available_controls.stop_recording}
              className="gap-2"
            >
              <Square className="h-4 w-4" />
              Stop
              <kbd className="rounded bg-black/30 px-1.5 font-mono text-[11px]">Esc</kbd>
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-5">
        {/* Episode bar: task, timer with progress, and the advance button. */}
        <section className="grid items-center gap-4 rounded-xl border border-gray-800 bg-gray-900/70 p-4 md:grid-cols-[1fr_auto_1fr]">
          <div className="min-w-0">
            <p className="text-xs uppercase tracking-wider text-gray-500">Task</p>
            <p className="truncate text-sm text-gray-100" title={recordingConfig.single_task}>
              {recordingConfig.single_task || "—"}
            </p>
            <p className="mt-1 text-xs text-gray-500">
              Episode {currentEpisode} of {totalEpisodes} · {recordingConfig.fps} fps
            </p>
          </div>
          <div className="text-center md:min-w-[18rem]">
            <div className={`font-mono text-5xl font-bold leading-none tabular-nums ${phaseColor.timer}`}>
              {formatTime(phaseElapsedTime)}
              <span className="ml-2 text-base font-normal text-gray-500">/ {formatTime(phaseTimeLimit)}</span>
            </div>
            <div className="mt-3 h-1.5 w-full rounded-full bg-gray-800">
              <div
                className={`h-1.5 rounded-full transition-all duration-500 ${phaseColor.bar}`}
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
          <div className="flex md:justify-end">
            <Button
              onClick={handleExitEarly}
              disabled={
                !backendStatus.available_controls.exit_early ||
                optimisticPhase !== null ||
                currentPhase === "completed"
              }
              className={`w-full py-6 text-base font-semibold text-white disabled:opacity-50 md:w-auto md:px-8 ${phaseColor.button}`}
            >
              <PrimaryIcon className="mr-2 h-5 w-5" />
              {primaryLabel}
              {currentPhase !== "completed" && (
                <span className="ml-3 rounded bg-black/30 px-2 py-0.5 font-mono text-xs text-white/70">SPACE / →</span>
              )}
            </Button>
          </div>
        </section>

        {currentPhase === "completed" && (
          <p className="text-center text-sm text-gray-400">Recording complete — redirecting to upload…</p>
        )}

        {isMechArm ? (
          <MechArmControls
            active={!!mecharmControlsActive}
            pending={false}
            repeat
            onCommand={sendMechArmCommand}
            pump={backendStatus.pump_commanded}
            error={commandError || backendStatus.control_error}
            cartesian
            stepControls
            stepScale={backendStatus.step_scale ?? null}
            observation={backendStatus.observation}
            show3d
            leftExtra={cameraPanel}
            middleTop={controlModePanel}
            servosReleased={handGuiding || !!backendStatus.servos_released}
          />
        ) : (
          cameraPanel && <div className="mx-auto max-w-5xl">{cameraPanel}</div>
        )}

        <footer className="flex flex-wrap justify-center gap-x-5 gap-y-2 border-t border-gray-800 pt-4 text-xs text-gray-400">
          {[
            ["Space", "end episode / next"],
            ["←", "re-record"],
            ["Esc", "stop"],
            ...(isMechArm
              ? [
                  [moveKeys, "move / rotate"],
                  ["R", "position / orientation"],
                  ["1–6", "select joint"],
                  ["− +", "step joint"],
                  ["Z X", "step size"],
                  ["P", "pump"],
                ]
              : []),
          ].map(([keys, label]) => (
            <span key={keys} className="flex items-center gap-1.5">
              {keys.split(" ").map((key) => (
                <Kbd key={key}>{key}</Kbd>
              ))}
              <span>{label}</span>
            </span>
          ))}
        </footer>
      </main>

      <AlertDialog open={showStopConfirm} onOpenChange={setShowStopConfirm}>
        <AlertDialogContent className="border-gray-700 bg-gray-900 text-white">
          <AlertDialogHeader>
            <AlertDialogTitle>Stop recording?</AlertDialogTitle>
            <AlertDialogDescription className="text-gray-400">
              Saved episodes are kept. The session will end and you'll be taken to the upload page.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel className="border-gray-700 bg-gray-800 text-white hover:bg-gray-700">
              Keep recording
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={confirmStopRecording}
              className="bg-red-500 text-white hover:bg-red-600"
            >
              Stop
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

interface CameraFeedProps {
  baseUrl: string;
  name: string;
  // False during the preparing phase: show an empty slot until the camera is
  // connected and streaming. True once recording/resetting, when frames flow.
  live: boolean;
  // Width / height of the camera, so the box matches the video without letterbox.
  aspect: number;
}

// Renders one recording camera's window at its aspect ratio. During preparing it
// shows an empty placeholder; once live it plays the backend MJPEG stream. The
// browser renders a `multipart/x-mixed-replace` response natively in an <img>,
// so we just point it at /camera-feed/{name}. If the stream errors before frames
// flow (camera still warming up), retry with a cache-busting key after a delay.
const CameraFeed: React.FC<CameraFeedProps> = ({ baseUrl, name, live, aspect }) => {
  const [reloadKey, setReloadKey] = useState(0);
  const [hasError, setHasError] = useState(false);
  const retryRef = useRef<number | null>(null);

  const src = `${baseUrl}/camera-feed/${encodeURIComponent(name)}?k=${reloadKey}`;

  useEffect(() => {
    return () => {
      if (retryRef.current) window.clearTimeout(retryRef.current);
    };
  }, []);

  const handleError = useCallback(() => {
    setHasError(true);
    if (retryRef.current) window.clearTimeout(retryRef.current);
    retryRef.current = window.setTimeout(() => {
      setHasError(false);
      setReloadKey((k) => k + 1);
    }, 1500);
  }, []);

  return (
    <div
      style={{ aspectRatio: aspect }}
      className="relative flex w-full items-center justify-center overflow-hidden rounded-lg border border-gray-800 bg-gray-950"
    >
      {!live ? (
        <span className="text-sm text-gray-500">Getting ready…</span>
      ) : hasError ? (
        <span className="text-sm text-gray-500">Connecting feed…</span>
      ) : (
        <img
          src={src}
          alt={`${name} live feed`}
          onError={handleError}
          className="h-full w-full object-cover"
        />
      )}
      <span className="absolute bottom-2 left-2 rounded bg-black/60 px-2 py-0.5 text-xs text-gray-200">
        {name}
      </span>
    </div>
  );
};

export default Recording;
