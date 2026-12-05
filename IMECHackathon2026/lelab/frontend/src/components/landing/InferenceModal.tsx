import React, { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NumberInput } from "@/components/ui/number-input";
import { Label } from "@/components/ui/label";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { AlertTriangle, CheckCircle, Loader2, Play, VideoOff } from "lucide-react";
import { Checkbox } from "@/components/ui/checkbox";
import { RobotRecord, useRobots } from "@/hooks/useRobots";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";
import { apiRequest } from "@/lib/apiClient";
import { useNavigate } from "react-router-dom";
import {
  JobCheckpoint,
  PolicyConfigSummary,
  PlukPlayRelease,
  getCheckpointPolicyConfig,
  listJobCheckpoints,
} from "@/lib/checkpointsApi";
import { startInference } from "@/lib/inferenceApi";
import CheckpointDropdown from "@/components/jobs/CheckpointDropdown";
import { resolveCamera, useAvailableCameras, type CameraBinding } from "@/hooks/useAvailableCameras";
import { useCameraStream } from "@/hooks/useCameraStream";

const CameraThumbnail: React.FC<{ deviceId: string; paused: boolean }> = ({
  deviceId,
  paused,
}) => {
  const { videoRef, hasError } = useCameraStream(deviceId, paused);
  if (paused || hasError || !deviceId) {
    return (
      <div className="w-32 h-24 bg-gray-800 rounded border border-gray-700 flex flex-col items-center justify-center">
        <VideoOff className="w-5 h-5 text-gray-500 mb-1" />
        <span className="text-[10px] text-gray-500">
          {paused ? "Released" : "No preview"}
        </span>
      </div>
    );
  }
  return (
    <video
      ref={videoRef}
      autoPlay
      muted
      playsInline
      className="w-32 h-24 object-cover rounded border border-gray-700 bg-black"
    />
  );
};

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  robot: RobotRecord | null;
  jobId?: string;
  release?: PlukPlayRelease;
  initialStep: number | null;
  startSupervised?: boolean;
}

const DEFAULT_FPS = 30;
const confirmationCheckbox = "border-slate-400 bg-slate-950 focus-visible:ring-green-400 data-[state=checked]:border-green-500 data-[state=checked]:bg-green-600 data-[state=checked]:text-white";

const InferenceModal: React.FC<Props> = ({
  open,
  onOpenChange,
  robot,
  jobId,
  release,
  initialStep,
  startSupervised = false,
}) => {
  const { baseUrl, fetchWithHeaders } = useApi();
  const { toast } = useToast();
  const navigate = useNavigate();

  // Robot to run on: defaults to the one selected on the Landing page, but any
  // configured robot (SO-101 or MechArm270) can be picked here.
  const { records: robotRecords, availableNames: robotNames, selectedRecord } = useRobots();
  const [chosenRobotName, setChosenRobotName] = useState<string | null>(robot?.name ?? null);
  const [mecharmCalibrationOk, setMecharmCalibrationOk] = useState(false);
  const [mecharmWorkspaceOk, setMecharmWorkspaceOk] = useState(false);
  const [homeBeforeStart, setHomeBeforeStart] = useState(true);
  useEffect(() => {
    if (!open) return;
    setChosenRobotName((prev) => prev ?? robot?.name ?? selectedRecord?.name ?? robotNames[0] ?? null);
  }, [open, robot?.name, selectedRecord?.name, robotNames]);
  useEffect(() => {
    setMecharmCalibrationOk(false);
    setMecharmWorkspaceOk(false);
  }, [open, chosenRobotName]);
  const target: RobotRecord | null =
    (chosenRobotName ? robotRecords[chosenRobotName] : null) ?? robot;
  const isMechArm = target?.robot_type === "mecharm270";

  const [jobCheckpoints, setCheckpoints] = useState<JobCheckpoint[]>([]);
  const checkpoints: JobCheckpoint[] = release
    ? [{ step: 0, source: "hub", ref: release.policy_ref }] : jobCheckpoints;
  const [selectedStep, setSelectedStep] = useState<number | null>(initialStep);
  const selectedRef = checkpoints.find((c) => c.step === selectedStep)?.ref;
  const [task, setTask] = useState("");
  const [durationS, setDurationS] = useState(60);
  const [submitting, setSubmitting] = useState(false);
  const [mode, setMode] = useState<"step" | "approach" | "run" | "supervised">("step");
  const [taught, setTaught] = useState<Record<string, number[]>>({});
  const [poseSource, setPoseSource] = useState<"training" | "custom">("training");
  const [capturingPose, setCapturingPose] = useState<string | null>(null);
  const captureScope = useRef(0);
  const [mountFile, setMountFile] = useState<File | null>(null);
  const [poseFile, setPoseFile] = useState<File | null>(null);
  const [feedbackPath, setFeedbackPath] = useState("");

  useEffect(() => {
    setMode(startSupervised ? "supervised" : "step");
    setDurationS(startSupervised ? 420 : 60);
    setTaught({});
    setPoseSource("training");
    setCapturingPose(null);
    setMountFile(null);
    setPoseFile(null);
    setFeedbackPath("");
    setSubmitting(false);
    return () => { captureScope.current += 1; };
  }, [open, jobId, target?.name, target?.follower_port, selectedRef, selectedStep, startSupervised]);

  const [jobConfig, setPolicyConfig] = useState<PolicyConfigSummary | null>(null);
  const fetchedConfig = release ?? jobConfig;
  const policyConfig = fetchedConfig && fetchedConfig.policy_ref === selectedRef ? fetchedConfig : null;
  const [policyConfigLoading, setPolicyConfigLoading] = useState(false);
  const [policyConfigError, setPolicyConfigError] = useState<string | null>(null);

  const [cameraBindings, setCameraBindings] = useState<Record<string, CameraBinding>>({});
  const { cameras: availableCameras } = useAvailableCameras({
    enabled: open && !!policyConfig && !policyConfig.plukplay_scenario && Object.keys(policyConfig.image_features).length > 0,
  });
  useEffect(() => setCameraBindings({}), [target?.name, open]);

  // Load checkpoints when modal opens.
  useEffect(() => {
    if (!open || !jobId || release) return;
    let cancelled = false;
    listJobCheckpoints(baseUrl, fetchWithHeaders, jobId)
      .then((cks) => {
        if (cancelled) return;
        setCheckpoints(cks);
        if (cks.length > 0) {
          const latest = cks[cks.length - 1].step;
          setSelectedStep((prev) => (prev != null ? prev : latest));
        }
      })
      .catch(() => {
        if (cancelled) return;
        setCheckpoints([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open, baseUrl, fetchWithHeaders, jobId, release]);


  // Load policy config when step changes.
  useEffect(() => {
    if (!open || !jobId || release || !selectedRef || selectedStep == null) {
      setPolicyConfig(null);
      setPolicyConfigError(null);
      return;
    }
    let cancelled = false;
    setPolicyConfig(null);
    setPolicyConfigLoading(true);
    setPolicyConfigError(null);
    getCheckpointPolicyConfig(baseUrl, fetchWithHeaders, jobId, selectedStep)
      .then((cfg) => {
        if (cancelled) return;
        const publishedStage = /^plukplay\/scenario-([1-4])-.*-(?:sim|starttrial1-20261204)-v1@root$/.exec(selectedRef);
        if (publishedStage && cfg.plukplay_scenario !== Number(publishedStage[1])) {
          const profile = selectedRef.endsWith("-starttrial1-20261204-v1@root") ? "?profile=starttrial1" : "";
          throw new Error(`The station did not return the run mode for Stage ${publishedStage[1]}. Open /plukplay/${publishedStage[1]}${profile} to configure it.`);
        }
        if (!cfg.policy_ref && !cfg.plukplay_scenario) {
          // Generic checkpoints on older stations omit the ref. This response is bound to the selected step.
          setPolicyConfig({ ...cfg, policy_ref: selectedRef });
          return;
        }
        if (cfg.policy_ref !== selectedRef) {
          throw new Error("The station returned different checkpoint settings. Reopen this checkpoint to continue.");
        }
        setPolicyConfig(cfg);
      })
      .catch((e) => {
        if (cancelled) return;
        setPolicyConfig(null);
        setPolicyConfigError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setPolicyConfigLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, baseUrl, fetchWithHeaders, jobId, release, selectedStep, selectedRef]);

  function boundCamera(name: string) {
    const binding = cameraBindings[name] ?? target?.cameras.find(
      (camera) => camera.name.toLowerCase() === name.toLowerCase(),
    );
    return binding && resolveCamera(binding, availableCameras);
  }

  const expectedCameraNames = policyConfig
    ? Object.keys(policyConfig.image_features)
    : [];
  const allCamerasBound = expectedCameraNames.every((name) => boundCamera(name));
  const scenario = policyConfig?.plukplay_scenario;
  const trainingAvailable = scenario === 1 && mode === "supervised" && !!policyConfig?.has_training_poses;
  const useTrainingPoses = trainingAvailable && poseSource === "training";
  const usingRecordedRegistration = !!scenario && (mode === "step" || mode === "supervised") && !mountFile;
  useEffect(() => setMecharmWorkspaceOk(false), [scenario, usingRecordedRegistration, useTrainingPoses]);
  const standing = target?.cameras.find((cam) => cam.name === "standing_cam");
  const cameraReady = !!(standing?.unique_id || standing?.device_name) &&
    standing?.width === 640 && standing?.height === 480 && (standing.fps === 30 || standing.fps === 60);
  const missingInputs: string[] = [];
  if (scenario && mode !== "step") {
    if (!mountFile && mode !== "supervised") missingInputs.push("current mount pixels");
    if (!useTrainingPoses && !poseFile && !(mode === "supervised" && Object.keys(taught).length === 3))
      missingInputs.push(scenario === 1 && mode === "approach" ? "taught M6 approach pose" : "taught joint poses");
    if (mode === "run" && !feedbackPath.trim()) missingInputs.push("live feedback file path");
  }
  const showSingleStep = !!scenario && mode === "approach" && missingInputs.length > 0;
  const stepLabel = mountFile ? "Start one ACT step" : "Confirm recorded positions and start one ACT step";
  const stationReady =
    !!target &&
    target.is_clean &&
    (!isMechArm || (mecharmCalibrationOk && mecharmWorkspaceOk)) &&
    selectedRef != null &&
    !!policyConfig &&
    !policyConfigLoading && (scenario ? isMechArm && cameraReady && durationS >= 1 && durationS <= 900 : allCamerasBound) &&
    !submitting && !capturingPose;

  const handleStart = async (runMode: typeof mode) => {
    if (!target || !selectedRef || !policyConfig || !stationReady) return;
    if (runMode === mode ? missingInputs.length > 0 : !(showSingleStep && runMode === "step")) return;
    // Setting submitting=true makes every CameraPreview drop its
    // browser stream — required so the rollout subprocess can open the
    // same camera index via OpenCV without colliding on the device.
    setSubmitting(true);
    await new Promise((r) => setTimeout(r, 300));
    const cameraDict: Record<string, {
      type: string; camera_index?: number; width: number; height: number; fps?: number;
      device_name?: string; unique_id?: string;
    }> = {};
    for (const [name, dims] of Object.entries(scenario ? {} : policyConfig.image_features)) {
      const camera = boundCamera(name)!;
      cameraDict[name] = {
        type: "opencv",
        camera_index: camera.index,
        device_name: camera.name,
        unique_id: camera.uniqueId,
        width: dims.width,
        height: dims.height,
        fps: DEFAULT_FPS,
      };
    }
    try {
      const result = await startInference(baseUrl, fetchWithHeaders, {
        robot_name: target.name,
        plukplay: scenario ? {
          mode: runMode, same_camera_setup: (runMode === "step" || runMode === "supervised") && !mountFile,
          registered_tree_confirmed: mecharmWorkspaceOk,
          use_training_poses: runMode === "supervised" && useTrainingPoses,
          mount_pixels: mountFile ? JSON.parse(await mountFile.text()) : undefined,
          poses: useTrainingPoses || runMode === "step" ? undefined : poseFile ? JSON.parse(await poseFile.text()) : runMode === "supervised" ? taught : undefined,
          feedback: runMode === "run" ? feedbackPath.trim() : undefined,
        } : undefined,
        robot_type: target.robot_type ?? "so101",
        calibration_verified: isMechArm && mecharmCalibrationOk,
        interlock_confirmed: isMechArm && mecharmWorkspaceOk,
        home_before_start: isMechArm && !scenario && homeBeforeStart,
        follower_port: target.follower_port,
        follower_config: target.follower_config,
        policy_ref: selectedRef,
        task,
        cameras: cameraDict,
        duration_s: durationS,
      });
      if (!release) onOpenChange(false);
      navigate("/inference", { state: { plukplayRunId: result.run_id, supervised: runMode === "supervised" } });
    } catch (e) {
      toast({
        title: "Couldn't start inference",
        description: e instanceof Error ? e.message : String(e),
        variant: "destructive",
      });
      // Failure: bring the previews back so the user can adjust.
      setSubmitting(false);
    }
  };

  const onCameraBindingChange = (name: string, value: string) => {
    const camera = availableCameras.find((item) => item.available && item.index === Number(value));
    if (camera) setCameraBindings((prev) => ({ ...prev, [name]: {
      device_name: camera.name, device_id: camera.deviceId, unique_id: camera.uniqueId,
    } }));
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="bg-gray-900 border-gray-800 text-white sm:max-w-[600px] p-8 max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <div className="flex justify-center items-center mb-4">
            <div className="w-8 h-8 bg-green-500 rounded-full flex items-center justify-center">
              <Play className="w-4 h-4 text-white" />
            </div>
          </div>
          <DialogTitle className="text-white text-center text-2xl font-bold">
            {scenario ? `Configure PlukPlay Stage ${scenario}` : "Configure Inference"}
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-6 py-4">
          <DialogDescription className="text-gray-400 text-base leading-relaxed text-center">
            {scenario ? `Run PlukPlay Scenario ${scenario} on the saved MechArm and standing camera.`
              : "Pick a checkpoint and confirm hardware. The selected policy will drive the follower autonomously for the configured duration."}
          </DialogDescription>

          <div className="space-y-4">
            <h3 className="text-lg font-semibold text-white border-b border-gray-700 pb-2">
              Robot Configuration
            </h3>
            {robotNames.length > 0 && (
              <div className="space-y-2">
                <Label className="text-sm font-medium text-gray-300">Robot</Label>
                <Select
                  value={target?.name ?? ""}
                  onValueChange={(name) => {
                    setChosenRobotName(name);
                    setMecharmCalibrationOk(false);
                    setMecharmWorkspaceOk(false);
                  }}
                >
                  <SelectTrigger className="bg-gray-800 border-gray-700 text-white">
                    <SelectValue placeholder="Select a robot" />
                  </SelectTrigger>
                  <SelectContent className="bg-gray-900 border-gray-700 text-white">
                    {robotNames.map((name) => (
                      <SelectItem key={name} value={name}>
                        {name} —{" "}
                        {robotRecords[name]?.robot_type === "mecharm270" ? "MechArm270 M5" : "SO-101"}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            {!target ? (
              <Alert className="bg-amber-900/40 border-amber-700 text-amber-100">
                <AlertTriangle className="h-4 w-4" />
                <AlertDescription>
                  Configure a robot on the Landing page first.
                </AlertDescription>
              </Alert>
            ) : !target.is_clean ? (
              <Alert className="bg-amber-900/40 border-amber-700 text-amber-100">
                <AlertTriangle className="h-4 w-4" />
                <AlertDescription>
                  <strong>{target.name}</strong> is missing a calibration.
                  Configure it before running inference.
                </AlertDescription>
              </Alert>
            ) : (
              <div className="flex items-center gap-2 text-sm">
                <CheckCircle className="w-4 h-4 text-green-400" />
                <span className="text-slate-200">
                  Selected <strong>{target.name}</strong> ({isMechArm ? "MechArm270 M5" : "SO-101"}) via{" "}
                  <span className="font-mono">{target.follower_port || "no port"}</span>
                </span>
              </div>
            )}
            {target && isMechArm && (
              <div className="space-y-2 rounded-md border border-amber-700/60 bg-amber-900/20 p-3">
                <p className="text-xs text-amber-200">
                  The policy drives the MechArm autonomously. Out-of-range targets are clipped to the joint
                  limits and each step is limited to 2° from the measured pose. The software stop is not an
                  emergency stop.
                </p>
                <label className="flex items-start gap-2 text-sm text-slate-200">
                  <Checkbox
                    className={confirmationCheckbox}
                    checked={mecharmCalibrationOk}
                    onCheckedChange={(v) => setMecharmCalibrationOk(v === true)}
                  />
                  I verified the MechArm calibration.
                </label>
                <label className="flex items-start gap-2 text-sm text-slate-200">
                  <Checkbox
                    className={confirmationCheckbox}
                    checked={mecharmWorkspaceOk}
                    onCheckedChange={(v) => setMecharmWorkspaceOk(v === true)}
                  />
                  {scenario ? `The arm and tree match the registered Northstar layout. ${useTrainingPoses ? "The red basket is in its recorded position. " : ""}${usingRecordedRegistration ? "The standing camera is in its recorded position. " : ""}The workspace is clear, the cup is empty and the interlock works.`
                    : "The workspace is clear and I can reach the power switch."}
                </label>
                {!scenario && <label className="flex items-start gap-2 text-sm text-slate-200">
                  <Checkbox
                    checked={homeBeforeStart}
                    onCheckedChange={(v) => setHomeBeforeStart(v === true)}
                  />
                  <span>
                    Move to the home pose (all joints 0°) before starting.
                    <span className="block text-xs text-slate-400">
                      The arm straightens up first; make sure nothing is above or around it.
                    </span>
                  </span>
                </label>}
              </div>
            )}
          </div>

          <div className="space-y-4">
            <h3 className="text-lg font-semibold text-white border-b border-gray-700 pb-2">
              Checkpoint
            </h3>
            {checkpoints.length === 0 ? (
              <Alert className="bg-amber-900/40 border-amber-700 text-amber-100">
                <AlertTriangle className="h-4 w-4" />
                <AlertDescription>
                  No checkpoints available for this job yet.
                </AlertDescription>
              </Alert>
            ) : (
              <CheckpointDropdown
                checkpoints={checkpoints}
                selectedStep={selectedStep}
                onChange={setSelectedStep}
              />
            )}
          </div>

          <div className="space-y-4">
            <h3 className="text-lg font-semibold text-white border-b border-gray-700 pb-2">
              Run parameters
            </h3>
            {scenario && <div key={JSON.stringify([jobId, selectedRef, target?.name])} className="space-y-3">
              {scenario === 1 && <p className="text-sm text-slate-200">
                Check that the standing camera can see the apple at M6. If the arm blocks it, the run ends before the first step.
              </p>}
              <Label htmlFor="plukplay-mode">PlukPlay run mode</Label>
              <select id="plukplay-mode" className="block rounded bg-gray-800 p-2 text-sm"
                value={mode} onChange={(e) => {
                  const next = e.target.value as typeof mode;
                  setMode(next);
                  setDurationS(next === "run" || next === "supervised" ? 420 : 60);
                }}>
                <option value="step">Single ACT step · up to 2°, suction off</option>
                <option value="approach">Approach taught standoff · suction off</option>
                {scenario === 1 && <option value="supervised">Full supervised M6 harvest</option>}
                <option value="run">Full instrumented harvest</option>
              </select>
              <label className="block space-y-1 text-sm">
                {mode === "step" || mode === "supervised" ? "Mount pixels (leave empty for the recorded camera and tree positions)" : "Current mount pixels (JSON)"}
                <Input className="bg-gray-800 text-white file:text-slate-200" type="file" accept=".json,application/json"
                  onChange={(e) => setMountFile(e.target.files?.[0] ?? null)} />
              </label>
              {trainingAvailable && <label className="block space-y-1 text-sm">
                Pick and basket poses
                <select className="block rounded bg-gray-800 p-2 text-sm" value={poseSource}
                  onChange={(e) => setPoseSource(e.target.value as typeof poseSource)}>
                  <option value="training">Use training recordings</option>
                  <option value="custom">Use my station poses</option>
                </select>
              </label>}
              {useTrainingPoses && <p className="text-sm text-slate-200">
                M6 contact is estimated from paired M3 and M6 picks. The front standoff is 30 mm. Transfer and red-basket release use recorded starttrial1 poses.
              </p>}
              <label hidden={mode === "step" || useTrainingPoses} className={mode === "step" || useTrainingPoses ? "hidden" : "block space-y-1 text-sm"}>
                {mode === "supervised" ? "Use a saved poses file or capture the three poses below" : "Taught joint poses (JSON)"}
                <Input className="bg-gray-800 text-white file:text-slate-200" type="file" accept=".json,application/json"
                  onChange={(e) => setPoseFile(e.target.files?.[0] ?? null)} />
              </label>
              {mode === "supervised" && <>
                <p className="text-sm text-slate-200">ACT runs the pump and pauses for lift and release approval. Rim load is unmeasured and the attempt is unscored.</p>
                {!useTrainingPoses && !poseFile && <div className="space-y-2">
                  <p className="text-sm">Keep this form open. Use teleoperation in another tab to position the cup, then capture each stationary pose. Return to a clear view of M6 and end teleoperation before starting.</p>
                  {Object.entries({ "M6.approach": "M6 front standoff", "M6.contact": "Cup touching the mounted apple", "drop.1": "Release above red basket" }).map(([label, caption]) =>
                    <Button key={label} type="button" variant="outline" className="mr-2 text-gray-900"
                      disabled={!target || submitting || !!capturingPose} onClick={async () => {
                        if (!target) return;
                        const scope = captureScope.current;
                        setCapturingPose(label);
                        try {
                          const { joints } = await apiRequest<{ joints: number[] }>(baseUrl, fetchWithHeaders,
                            "/inference/supervised/pose/" + encodeURIComponent(target.name), { method: "POST", action: "Capture pose" });
                          if (scope === captureScope.current) setTaught((current) => ({ ...current, [label]: joints }));
                        } catch (error) {
                          if (scope === captureScope.current) toast({ title: "Pose capture failed", description: error instanceof Error ? error.message : String(error), variant: "destructive" });
                        } finally {
                          if (scope === captureScope.current) setCapturingPose(null);
                        }
                      }}>{capturingPose === label ? "Capturing…" : taught[label] ? "Recapture" : "Capture"} · {caption}</Button>)}
                </div>}
              </>}
              {mode === "run" && <label className="block space-y-1 text-sm">
                Live vacuum, rim and basket feedback file on the station
                <Input placeholder="/absolute/path/to/live-state.json" value={feedbackPath}
                  onChange={(e) => setFeedbackPath(e.target.value)} />
              </label>}
              {!isMechArm && <p className="text-sm text-amber-300">Select the saved MechArm270 to run this scenario.</p>}
            </div>}
            {policyConfig?.requires_task ? (
              <div className="space-y-2">
                <Label htmlFor="task" className="text-sm font-medium text-gray-300">
                  Task description
                </Label>
                <Input
                  id="task"
                  value={task}
                  onChange={(e) => setTask(e.target.value)}
                  placeholder="e.g., pick up the red block"
                  className="bg-gray-800 border-gray-700 text-white"
                />
                <p className="text-xs text-gray-500">
                  This policy is language-conditioned ({policyConfig.policy_type}).
                </p>
              </div>
            ) : null}
            <div className="space-y-2">
              <Label htmlFor="durationS" className="text-sm font-medium text-gray-300">
                Max duration (seconds)
              </Label>
              <NumberInput
                id="durationS"
                min={1}
                value={durationS}
                onChange={(v) => {
                  if (v !== undefined) setDurationS(v);
                }}
                className="bg-gray-800 border-gray-700 text-white"
              />
            </div>
          </div>

          <div className="space-y-4">
            <h3 className="text-lg font-semibold text-white border-b border-gray-700 pb-2">
              Cameras
            </h3>
            {policyConfigLoading ? (
              <div className="flex items-center gap-2 text-sm text-slate-400">
                <Loader2 className="w-4 h-4 animate-spin" />
                Reading policy config…
              </div>
            ) : policyConfigError ? (
              <Alert className="bg-red-900/40 border-red-700 text-red-100">
                <AlertTriangle className="h-4 w-4" />
                <AlertDescription>
                  Couldn't load policy config: {policyConfigError}
                </AlertDescription>
              </Alert>
            ) : !policyConfig ? null : scenario ? (
              <p className={cameraReady ? "text-sm text-gray-300" : "text-sm text-amber-300"}>
                {cameraReady ? `standing_cam · ${standing.device_name || standing.unique_id} · 640 × 480 at ${standing.source_fps ?? standing.fps} fps`
                  : "In the saved robot configuration, bind standing_cam by name at 640 × 480 and select 30 or 60 fps for this camera."}
              </p>
            ) : expectedCameraNames.length === 0 ? (
              <p className="text-xs text-gray-500">
                This policy doesn't use cameras.
              </p>
            ) : (
              <div className="space-y-3">
                <p className="text-xs text-gray-500">
                  Bind a physical camera to each name the policy was trained
                  with. Resolution comes from the checkpoint.
                </p>
                {expectedCameraNames.map((name) => {
                  const dims = policyConfig.image_features[name];
                  const bound = boundCamera(name);
                  return (
                    <div key={name} className="flex items-center gap-3">
                      <div className="flex-1">
                        <Label className="text-sm font-medium text-gray-200">
                          {name}
                        </Label>
                        <p className="text-xs text-gray-500">
                          {dims.width}×{dims.height}
                        </p>
                      </div>
                      <Select
                        value={bound ? String(bound.index) : ""}
                        onValueChange={(v) => onCameraBindingChange(name, v)}
                      >
                        <SelectTrigger className="bg-gray-800 border-gray-700 text-white w-56">
                          <SelectValue placeholder="Select a camera" />
                        </SelectTrigger>
                        <SelectContent className="bg-gray-900 border-gray-700 text-white">
                          {availableCameras.length === 0 ? (
                            <div className="px-2 py-1.5 text-xs text-gray-500">
                              No cameras detected
                            </div>
                          ) : (
                            availableCameras.map((cam) => (
                              <SelectItem
                                key={cam.index}
                                value={String(cam.index)}
                              >
                                #{cam.index} — {cam.name}
                              </SelectItem>
                            ))
                          )}
                        </SelectContent>
                      </Select>
                      <CameraThumbnail deviceId={bound?.deviceId ?? ""} paused={submitting} />
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {missingInputs.length > 0 && <p id="plukplay-missing-inputs" role="status" className="text-sm text-amber-200">
            {mode === "approach" ? "The taught approach needs" : "The full harvest needs"} {missingInputs.join(", ")}.
          </p>}
          {scenario && (mode === "step" || showSingleStep) && !mountFile && <p id="plukplay-step-registration" className="text-sm text-slate-200">
            Start one step with the saved mount positions if the standing camera and tree are still in their recorded positions.
            If either moved, choose the current mount-pixels file.
          </p>}
          <div className="flex flex-col sm:flex-row sm:flex-wrap gap-4 justify-center pt-4">
            <Button
              onClick={() => handleStart(mode)}
              disabled={!stationReady || missingInputs.length > 0}
              aria-describedby={missingInputs.length ? "plukplay-missing-inputs" : scenario && mode === "step" && !mountFile ? "plukplay-step-registration" : undefined}
              className="w-full sm:w-auto h-auto whitespace-normal bg-green-500 hover:bg-green-600 text-white px-5 py-3 text-lg disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Play className="w-5 h-5 mr-2" />
              {submitting ? "Starting…" : !scenario ? "Start Inference" : mode === "step" ? stepLabel : mode === "approach" ? "Start taught approach" : mode === "supervised" ? "Start supervised M6 harvest" : "Start full harvest"}
            </Button>
            {showSingleStep && <Button
              onClick={() => handleStart("step")}
              disabled={!stationReady}
              aria-describedby={mountFile ? undefined : "plukplay-step-registration"}
              className="w-full sm:w-auto h-auto whitespace-normal bg-green-600 hover:bg-green-700 text-white px-5 py-3"
            >
              {stepLabel}
            </Button>}
            <Button
              onClick={() => onOpenChange(false)}
              variant="outline"
              className="w-full sm:w-auto border-gray-500 hover:border-gray-200 px-10 py-6 text-lg text-zinc-500 bg-zinc-900 hover:bg-zinc-800"
            >
              Cancel
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
};

export default InferenceModal;
