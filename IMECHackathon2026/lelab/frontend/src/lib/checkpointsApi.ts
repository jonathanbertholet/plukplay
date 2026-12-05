import { ApiError, Fetcher, apiRequest } from "./apiClient";
import { listJobs } from "./jobsApi";

export interface JobCheckpoint {
  step: number;
  source: "local" | "hub";
  ref: string;
}

export interface PolicyConfigSummary {
  plukplay_scenario?: number;
  has_training_poses?: boolean;
  policy_ref: string;
  policy_type: string | null;
  image_features: Record<string, { height: number; width: number }>;
  requires_task: boolean;
}

export interface PlukPlayRelease extends PolicyConfigSummary {
  plukplay_scenario: number;
}

export async function getPlukPlayRelease(baseUrl: string, fetcher: Fetcher, stage: number, signal?: AbortSignal, profile = "sim") {
  let config: PolicyConfigSummary;
  const suffix = profile === "starttrial1" ? "-starttrial1-20261204-v1" : "-sim-v1";
  const path = `/plukplay/releases/${stage}` + (profile === "starttrial1" ? "?profile=starttrial1" : "");
  try {
    config = await apiRequest<PolicyConfigSummary>(baseUrl, fetcher, path, {
      cache: "no-store", signal, action: "Load PlukPlay checkpoint",
    });
  } catch (error) {
    // A station running the previous server can use its existing checkpoint registry.
    if (!(error instanceof ApiError) || error.status !== 404) throw error;
    const jobs = await listJobs(baseUrl, fetcher, 1000, signal);
    const imported = jobs.find((job) => job.runner === "imported" && job.hf_repo_id?.startsWith(`plukplay/scenario-${stage}-`) && job.hf_repo_id.endsWith(suffix));
    if (!imported) throw new Error(`The station has no registered PlukPlay Stage ${stage} checkpoint. Import this release from the dashboard.`);
    config = await getCheckpointPolicyConfig(baseUrl, fetcher, imported.id, 0, signal);
    if (config.policy_ref !== `${imported.hf_repo_id}@root`) throw new Error("The imported checkpoint reference has changed.");
  }
  if (config.plukplay_scenario !== stage || !config.policy_ref?.endsWith(suffix + "@root")) {
    throw new Error(`The station did not return the checkpoint for Stage ${stage}.`);
  }
  return { ...config, plukplay_scenario: stage };
}

export async function listJobCheckpoints(
  baseUrl: string,
  fetcher: Fetcher,
  jobId: string,
  signal?: AbortSignal,
): Promise<JobCheckpoint[]> {
  const body = await apiRequest<{ checkpoints: JobCheckpoint[] }>(
    baseUrl,
    fetcher,
    `/jobs/${jobId}/checkpoints`,
    { signal, action: "List checkpoints" },
  );
  return body.checkpoints;
}

export async function getCheckpointPolicyConfig(
  baseUrl: string,
  fetcher: Fetcher,
  jobId: string,
  step: number,
  signal?: AbortSignal,
): Promise<PolicyConfigSummary> {
  return apiRequest<PolicyConfigSummary>(
    baseUrl,
    fetcher,
    `/jobs/${jobId}/checkpoints/${step}/policy-config`,
    { signal, cache: "no-store", action: "Load policy config" },
  );
}
