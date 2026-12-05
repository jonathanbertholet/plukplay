import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Bot, Home, OctagonX, ShieldAlert, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import MechArmControls, { type MechArmCommand } from "@/components/control/MechArmControls";
import StationCameraFeed from "@/components/control/StationCameraFeed";
import { useApi } from "@/contexts/ApiContext";
import { apiRequest, ApiError } from "@/lib/apiClient";
import { keyLabel, useMechArmKeymap } from "@/lib/mecharmKeymap";

interface TeleoperationStatus {
  teleoperation_active: boolean;
  observation: Record<string, number>;
  error: string | null;
  control_error: string | null;
  servos_released?: boolean;
  step_scale?: number | null;
}

const MechArmTeleoperation = () => {
  const { state } = useLocation();
  const navigate = useNavigate();
  const { baseUrl, fetchWithHeaders } = useApi();
  const token: string = state?.control_token ?? "";
  const [status, setStatus] = useState<TeleoperationStatus | null>(null);
  const keymap = useMechArmKeymap();
  const moveKeys = (["w", "a", "s", "d", "q", "e"] as const).map((c) => keyLabel(keymap[c])).join(" ");
  const [error, setError] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const stopped = useRef(false);
  const connected = useRef(false);

  const sessionFetch = useCallback((url: string, options: RequestInit = {}) =>
    fetchWithHeaders(url, {
      ...options,
      headers: { ...options.headers, "X-MechArm-Token": token },
    }), [fetchWithHeaders, token]);

  const stop = useCallback(async () => {
    if (!token || stopped.current) return;
    stopped.current = true;
    connected.current = false;
    setStopping(true);
    try {
      const result = await apiRequest<{ success: boolean; message: string }>(
        baseUrl, sessionFetch, "/stop-teleoperation",
        { method: "POST", action: "Stop teleoperation" }
      );
      if (!result.success) throw new Error(result.message);
      navigate("/");
    } catch (failure) {
      stopped.current = false;
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setStopping(false);
    }
  }, [baseUrl, sessionFetch, navigate, token]);

  useEffect(() => {
    if (!token) {
      setError("No control session. Start MechArm teleoperation from the home page.");
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        await apiRequest(baseUrl, sessionFetch, "/mecharm-teleop-heartbeat", { method: "POST" });
        const next = await apiRequest<TeleoperationStatus>(
          baseUrl, sessionFetch, "/teleoperation-status"
        );
        if (cancelled) return;
        connected.current = next.teleoperation_active && !stopped.current;
        setStatus(next);
        setError(next.error);
        if (!next.teleoperation_active) {
          window.dispatchEvent(new Event("lelab:control-session-ended"));
          return;
        }
      } catch (failure) {
        if (cancelled) return;
        connected.current = false;
        const next = await apiRequest<TeleoperationStatus>(
          baseUrl, sessionFetch, "/teleoperation-status"
        ).catch((statusFailure) => {
          console.error("Could not retrieve MechArm shutdown status:", statusFailure);
          return null;
        });
        if (cancelled) return;
        if (next) setStatus(next);
        setError(next?.error || (failure instanceof Error ? failure.message : String(failure)));
        if ((next && !next.teleoperation_active) || (failure instanceof ApiError && [403, 409].includes(failure.status))) {
          window.dispatchEvent(new Event("lelab:control-session-ended"));
          return;
        }
      }
      if (!cancelled) timer = setTimeout(poll, 500);
    };
    void poll();

    const leave = () => {
      connected.current = false;
      if (stopped.current) return;
      stopped.current = true;
      void sessionFetch(`${baseUrl}/stop-teleoperation`, {
        method: "POST", keepalive: true,
      }).catch((failure) => console.error("MechArm stop request failed:", failure));
    };
    window.addEventListener("pagehide", leave);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, [baseUrl, sessionFetch, token]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.repeat) void stop();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [stop]);

  const sendCommand = useCallback(async (key: MechArmCommand) => {
    // Requests are not serialised: repeated clicks each queue a step on the server.
    if (!connected.current || document.hidden) return;
    try {
      await apiRequest(baseUrl, sessionFetch, "/mecharm-teleop-command", {
        method: "POST", body: { key, sent_at: Date.now() / 1000 }, action: "MechArm control",
      });
      setError(null);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  }, [baseUrl, sessionFetch]);

  const isActive = !!status?.teleoperation_active && connected.current && !stopping;
  const sessionState: { label: string; dot: string; pill: string } = stopping
    ? { label: "Stopping", dot: "bg-amber-400 animate-pulse", pill: "border-amber-500/40 bg-amber-500/10 text-amber-200" }
    : isActive
      ? status?.servos_released
        ? { label: "Servos released", dot: "bg-amber-400", pill: "border-amber-500/40 bg-amber-500/10 text-amber-200" }
        : { label: "Connected", dot: "bg-emerald-400 animate-pulse", pill: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200" }
      : status?.error
        ? { label: "Stopped with error", dot: "bg-red-500", pill: "border-red-500/40 bg-red-500/10 text-red-200" }
        : status || !token
          ? { label: token ? "Not running" : "No session", dot: "bg-gray-500", pill: "border-gray-600 bg-gray-800 text-gray-300" }
          : { label: "Connecting", dot: "bg-gray-400 animate-pulse", pill: "border-gray-600 bg-gray-800 text-gray-300" };
  const fatalError = !isActive ? error || status?.error : null;
  const commandError = isActive ? error || status?.control_error : null;

  return (
    <div className="min-h-screen bg-black text-white">
      <header className="sticky top-0 z-20 border-b border-gray-800 bg-black/80 backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <Bot className="h-6 w-6 text-emerald-400" />
            <div>
              <h1 className="text-lg font-semibold leading-tight">MechArm270 M5</h1>
              <p className="text-xs text-gray-400">Keyboard teleoperation · no dataset recorded</p>
            </div>
            <span
              role="status"
              aria-live="polite"
              className={`ml-2 inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${sessionState.pill}`}
            >
              <span className={`h-2 w-2 rounded-full ${sessionState.dot}`} />
              {sessionState.label}
            </span>
          </div>
          {token && status?.teleoperation_active !== false ? (
            <Button variant="destructive" disabled={stopping} onClick={() => void stop()} className="gap-2">
              <Square className="h-4 w-4" />
              {stopping ? "Stopping..." : "Stop"}
              <kbd className="rounded bg-black/30 px-1.5 font-mono text-[11px]">Esc</kbd>
            </Button>
          ) : (
            <Button variant="outline" onClick={() => navigate("/")} className="gap-2 border-gray-600 bg-gray-900 text-gray-200 hover:bg-gray-800">
              <Home className="h-4 w-4" />
              Return home
            </Button>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-5">
        <p className="flex items-start gap-2 text-xs text-amber-200/80">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          Experimental control. The software stop is not an emergency stop, and turning the pump off on exit may
          release a held object. Keep the physical power switch within reach.
        </p>

        {fatalError && (
          <div role="alert" className="flex items-start gap-3 rounded-xl border border-red-500/50 bg-red-500/10 p-4">
            <OctagonX className="mt-0.5 h-5 w-5 shrink-0 text-red-400" />
            <div className="space-y-1">
              <p className="font-semibold text-red-200">Teleoperation stopped</p>
              <p className="break-words text-sm text-red-200/80">{fatalError}</p>
            </div>
          </div>
        )}

        <MechArmControls
          active={isActive}
          pending={false}
          repeat
          onCommand={sendCommand}
          pump={status?.observation.pump == null ? null : !!status.observation.pump}
          error={commandError}
          cartesian
          servoControls
          servosReleased={!!status?.servos_released}
          stepControls
          stepScale={status?.step_scale ?? null}
          observation={status?.observation}
          show3d
          leftExtra={<StationCameraFeed />}
        />

        <footer className="flex flex-wrap justify-center gap-x-5 gap-y-2 border-t border-gray-800 pt-4 text-xs text-gray-400">
          {[
            [moveKeys, "move / rotate"],
            ["R", "position / orientation"],
            ["1–6", "select joint"],
            ["− +", "step joint"],
            ["Z X", "step size"],
            ["P", "pump"],
            ["Esc", "stop"],
          ].map(([keys, label]) => (
            <span key={keys} className="flex items-center gap-1.5">
              {keys.split(" ").map((key) => (
                <kbd key={key} className="rounded border border-gray-700 bg-gray-900 px-1.5 py-0.5 font-mono text-[11px] text-gray-200">
                  {key}
                </kbd>
              ))}
              <span>{label}</span>
            </span>
          ))}
        </footer>
      </main>
    </div>
  );
};

export default MechArmTeleoperation;
