import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import InferenceModal from "@/components/landing/InferenceModal";
import { useApi } from "@/contexts/ApiContext";
import { getPlukPlayRelease } from "@/lib/checkpointsApi";

export default function PlukPlay() {
  const { stage } = useParams();
  const { baseUrl, fetchWithHeaders } = useApi();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const profile = params.get("profile") ?? "sim";
  const validStage = /^[1-4]$/.test(stage ?? "");
  const validProfile = profile === "sim" || profile === "starttrial1";
  const { data: release, error } = useQuery({
    queryKey: ["plukplay-release", baseUrl, stage, profile],
    queryFn: ({ signal }) => getPlukPlayRelease(baseUrl, fetchWithHeaders, Number(stage), signal, profile),
    enabled: validStage && validProfile,
    retry: false,
  });

  if (release) {
    return <InferenceModal key={release.policy_ref} open release={release} initialStep={0} robot={null}
      startSupervised={stage === "1" && params.get("mode") === "supervised"}
      onOpenChange={(open) => { if (!open) navigate("/"); }} />;
  }
  return (
    <main className="min-h-screen bg-slate-900 p-8 text-slate-200">
      <p>{!validStage ? "Choose PlukPlay stage 1, 2, 3 or 4." : !validProfile ? "Choose the sim or starttrial1 profile." : error?.message ?? "Loading checkpoint…"}</p>
      <Link to="/" className="mt-4 inline-block underline">Back to dashboard</Link>
    </main>
  );
}
