import { useEffect, useState } from "react";
import { Power, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useApi } from "@/contexts/ApiContext";
import { apiRequest, ApiError } from "@/lib/apiClient";

interface PumpStatus {
  commanded_on: boolean | null;
  commanded_at: number | null;
  measured_on: null;
  error: string | null;
  blocked_reason: string | null;
}

const PumpControls = ({ robotName }: { robotName: string }) => {
  const { baseUrl, fetchWithHeaders } = useApi();
  const [status, setStatus] = useState<PumpStatus | null>(null);
  const [busy, setBusy] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [available, setAvailable] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const next = await apiRequest<PumpStatus>(
          baseUrl, fetchWithHeaders, `/pump/status/${encodeURIComponent(robotName)}`,
          { signal: controller.signal, action: "Read pump status" },
        );
        if (!cancelled) {
          setAvailable(true);
          setConnectionError(null);
          setStatus((previous) => (
            (previous?.commanded_at ?? 0) > (next.commanded_at ?? 0) ? previous : next
          ));
        }
      } catch (failure) {
        if (!cancelled) {
          if (failure instanceof ApiError && failure.status === 404) {
            // A running server can still be on the previous backend while an
            // operator finishes its session. Show controls after it restarts.
            setAvailable(false);
            setConnectionError(null);
          } else {
            setAvailable(true);
            setConnectionError(failure instanceof Error ? failure.message : String(failure));
          }
        }
      }
      if (!cancelled) timer = setTimeout(refresh, 2000);
    };
    void refresh();
    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [baseUrl, fetchWithHeaders, robotName]);

  const command = async (enabled: boolean) => {
    setBusy(enabled);
    setError(null);
    try {
      const next = await apiRequest<PumpStatus>(baseUrl, fetchWithHeaders, "/pump", {
        method: "POST", body: { robot_name: robotName, enabled },
        action: enabled ? "Turn pump on" : "Turn pump off",
      });
      setStatus(next);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(null);
    }
  };

  const lastCommand = status?.commanded_on == null ? "Unknown" : status.commanded_on ? "On" : "Off";
  const disabled = busy !== null || !!status?.blocked_reason;
  if (!available) return null;
  return (
    <div className="mt-2 rounded-lg border border-gray-600 bg-gray-900/60 p-3 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-gray-100">Suction pump</p>
        <p className="text-xs text-gray-300" aria-live="polite">Last command: {lastCommand}</p>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <Button type="button" disabled={disabled} onClick={() => void command(true)}
          className="gap-2 bg-emerald-700 text-white hover:bg-emerald-600">
          <Power className="h-4 w-4" />{busy === true ? "Sending…" : "Pump on"}
        </Button>
        <Button type="button" disabled={disabled} onClick={() => void command(false)}
          className="gap-2 bg-red-700 text-white hover:bg-red-600">
          <Square className="h-4 w-4" />{busy === false ? "Releasing…" : "Pump off"}
        </Button>
      </div>
      <p className="text-xs text-gray-400">
        Works without starting teleoperation. Off releases suction.
        The last command does not measure vacuum or confirm the motor stopped.
      </p>
      {status?.blocked_reason && <p className="text-xs text-amber-300">{status.blocked_reason}</p>}
      {(error || connectionError || status?.error) && <p role="alert" className="text-sm text-red-300">{error || connectionError || status?.error}</p>}
    </div>
  );
};

export default PumpControls;
