import { Fetcher, apiRequest } from "./apiClient";

export interface StartInferenceRequest {
  robot_name?: string;
  plukplay?: {
    mode: "step" | "approach" | "run" | "supervised";
    same_camera_setup: boolean;
    use_training_poses?: boolean;
    registered_tree_confirmed: boolean;
    mount_pixels?: Record<string, [number, number]>;
    poses?: Record<string, number[]>;
    feedback?: string;
  };
  follower_port: string;
  follower_config: string;
  policy_ref: string;
  task: string;
  cameras: Record<string, {
    type: string;
    camera_index?: number;
    device_name?: string;
    unique_id?: string;
    width: number;
    height: number;
    fps?: number;
  }>;
  duration_s: number;
  robot_type?: "so101" | "mecharm270";
  /** MechArm270 only: the same confirmations teleoperation/recording require. */
  calibration_verified?: boolean;
  interlock_confirmed?: boolean;
  /** MechArm270 only: move to the home pose (all joints 0°) before the policy starts. */
  home_before_start?: boolean;
}

export interface InferenceStatus {
  inference_active: boolean;
  started_at: number | null;
  rollout_started_at: number | null;
  elapsed_s: number;
  rollout_elapsed_s: number;
  duration_s: number | null;
  policy_ref: string | null;
  log_path: string | null;
  exited?: boolean;
  exit_code?: number | null;
  error?: string | null;
  cameras?: string[];
  awaiting_operator?: "lift" | "release" | null;
  plukplay_mode?: "step" | "approach" | "run" | "supervised" | null;
  qualification?: "unscored";
}

export function confirmSupervisedAction(baseUrl: string, fetcher: Fetcher, runId: string, gate: "lift" | "release") {
  return apiRequest(baseUrl, fetcher, "/inference/supervised/confirm", {
    method: "POST", body: { run_id: runId, gate }, action: "Authorize " + gate,
  });
}

export async function startInference(
  baseUrl: string,
  fetcher: Fetcher,
  request: StartInferenceRequest,
): Promise<{ message: string; log_path: string; run_id?: string }> {
  return apiRequest(
    baseUrl,
    fetcher,
    "/start-inference",
    { method: "POST", body: request, action: "Start inference" },
  );
}

export async function stopInference(
  baseUrl: string,
  fetcher: Fetcher,
  runId?: string,
): Promise<{ message: string }> {
  return apiRequest<{ message: string }>(baseUrl, fetcher, runId ? "/inference/stop" : "/stop-inference", {
    method: "POST",
    body: runId ? { run_id: runId } : undefined,
    action: "Stop inference",
  });
}

export function heartbeatInference(baseUrl: string, fetcher: Fetcher, runId: string) {
  return apiRequest<InferenceStatus>(baseUrl, fetcher, "/inference/heartbeat", {
    method: "POST", body: { run_id: runId }, action: "Monitor PlukPlay",
  });
}

export async function getInferenceStatus(
  baseUrl: string,
  fetcher: Fetcher,
  signal?: AbortSignal,
): Promise<InferenceStatus> {
  return apiRequest<InferenceStatus>(baseUrl, fetcher, "/inference-status", {
    signal,
    action: "Get inference status",
  });
}
