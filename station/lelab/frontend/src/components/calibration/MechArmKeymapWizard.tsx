import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle, Circle, Keyboard, Loader2, Play, RotateCcw, Save, SkipForward, Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { useApi } from "@/contexts/ApiContext";
import { apiRequest } from "@/lib/apiClient";
import { cn } from "@/lib/utils";
import {
  CARTESIAN_MOVES,
  DEFAULT_KEYMAP,
  RESERVED_KEYS,
  keyLabel,
  normalizeKey,
  resetKeymap,
  saveKeymap,
  useMechArmKeymap,
  type CartesianCommand,
  type MechArmKeymap,
} from "@/lib/mecharmKeymap";

/** Steps of 5 mm performed per move so the direction is clearly visible. */
const STEPS_PER_MOVE = 3;
const STEP_SPACING_MS = 300;
const SETTLE_MS = 900;

type Phase = "idle" | "starting" | "moving" | "waiting" | "returning" | "stopping" | "done";

interface TeleopStatus {
  teleoperation_active: boolean;
  control_error: string | null;
  error: string | null;
  commands_executed?: number;
  commands_rejected?: number;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

interface MechArmKeymapWizardProps {
  port: string;
  /** Disable while another calibration is using the arm. */
  disabled?: boolean;
}

/**
 * Calibration wizard for the WASD-style end-effector keys. The arm performs each
 * predefined move in turn; the user presses the key they want for it; the arm
 * then undoes exactly the steps that ran.
 */
const MechArmKeymapWizard = ({ port, disabled = false }: MechArmKeymapWizardProps) => {
  const { baseUrl, fetchWithHeaders } = useApi();
  const currentKeymap = useMechArmKeymap();
  const [confirmed, setConfirmed] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [index, setIndex] = useState(0);
  const [assigned, setAssigned] = useState<Partial<MechArmKeymap>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const tokenRef = useRef<string | null>(null);
  const heartbeatRef = useRef<ReturnType<typeof setInterval>>();
  const forwardStepsRef = useRef(0);
  const abortedRef = useRef(false);
  const assignedRef = useRef<Partial<MechArmKeymap>>({});
  assignedRef.current = assigned;

  const sessionFetch = useCallback(
    (url: string, options: RequestInit = {}) =>
      fetchWithHeaders(url, {
        ...options,
        headers: { ...options.headers, "X-MechArm-Token": tokenRef.current ?? "" },
      }),
    [fetchWithHeaders],
  );

  const getStatus = useCallback(
    () => apiRequest<TeleopStatus>(baseUrl, sessionFetch, "/teleoperation-status"),
    [baseUrl, sessionFetch],
  );

  const stopSession = useCallback(
    async (keepalive = false) => {
      clearInterval(heartbeatRef.current);
      if (!tokenRef.current) return;
      try {
        await sessionFetch(`${baseUrl}/stop-teleoperation`, { method: "POST", keepalive });
      } catch (failure) {
        console.error("Key-mapping session stop failed:", failure);
      }
      tokenRef.current = null;
    },
    [baseUrl, sessionFetch],
  );

  // Always release the arm if the page is left mid-wizard.
  useEffect(() => () => void stopSession(true), [stopSession]);

  /** Send ``count`` steps of ``command`` and return how many actually executed. */
  const runSteps = useCallback(
    async (command: CartesianCommand, count: number) => {
      const before = await getStatus();
      const baseExecuted = before.commands_executed ?? 0;
      const baseTotal = baseExecuted + (before.commands_rejected ?? 0);
      for (let i = 0; i < count; i++) {
        if (abortedRef.current) break;
        await apiRequest(baseUrl, sessionFetch, "/mecharm-teleop-command", {
          method: "POST",
          body: { key: command, sent_at: Date.now() / 1000 },
          action: "Move",
        });
        await sleep(STEP_SPACING_MS);
      }
      let status = before;
      const deadline = Date.now() + 5000;
      while (Date.now() < deadline) {
        status = await getStatus();
        if (!status.teleoperation_active) throw new Error(status.error || "Teleoperation session ended");
        const total = (status.commands_executed ?? 0) + (status.commands_rejected ?? 0);
        if (total >= baseTotal + count) break;
        await sleep(150);
      }
      await sleep(SETTLE_MS);
      return {
        executed: (status.commands_executed ?? 0) - baseExecuted,
        reason: status.control_error,
      };
    },
    [baseUrl, sessionFetch, getStatus],
  );

  const fail = useCallback(
    async (failure: unknown) => {
      abortedRef.current = true;
      setError(failure instanceof Error ? failure.message : String(failure));
      setPhase("stopping");
      await stopSession();
      setPhase("idle");
    },
    [stopSession],
  );

  const performMove = useCallback(
    async (moveIndex: number) => {
      const move = CARTESIAN_MOVES[moveIndex];
      setIndex(moveIndex);
      setPhase("moving");
      setNotice(null);
      try {
        const { executed, reason } = await runSteps(move.command, STEPS_PER_MOVE);
        if (abortedRef.current) return;
        forwardStepsRef.current = executed;
        if (executed < STEPS_PER_MOVE) {
          setNotice(
            executed === 0
              ? `The arm could not move ${move.label.toLowerCase()} from this pose${reason ? ` (${reason})` : ""}. You can still assign a key.`
              : `Only ${executed} of ${STEPS_PER_MOVE} steps ran${reason ? ` (${reason})` : ""}.`,
          );
        }
        setPhase("waiting");
      } catch (failure) {
        await fail(failure);
      }
    },
    [runSteps, fail],
  );

  const finish = useCallback(async () => {
    setPhase("stopping");
    await stopSession();
    setPhase("done");
  }, [stopSession]);

  /** Undo the forward steps, then go to the next move (or repeat this one). */
  const returnAndContinue = useCallback(
    async (next: number | "repeat") => {
      const move = CARTESIAN_MOVES[index];
      setPhase("returning");
      try {
        if (forwardStepsRef.current > 0) {
          const { executed } = await runSteps(move.opposite, forwardStepsRef.current);
          if (executed < forwardStepsRef.current) {
            setNotice("The arm could not fully return to its start pose; check it before continuing.");
          }
          forwardStepsRef.current = 0;
        }
        if (abortedRef.current) return;
        if (next === "repeat") await performMove(index);
        else if (next < CARTESIAN_MOVES.length) await performMove(next);
        else await finish();
      } catch (failure) {
        await fail(failure);
      }
    },
    [index, runSteps, performMove, finish, fail],
  );

  const assign = useCallback(
    (key: string) => {
      const move = CARTESIAN_MOVES[index];
      if (key in RESERVED_KEYS) {
        setNotice(`${keyLabel(key)} is already used for ${RESERVED_KEYS[key]}. Choose another key.`);
        return;
      }
      const taken = CARTESIAN_MOVES.find(
        ({ command }) => command !== move.command && assignedRef.current[command] === key,
      );
      if (taken) {
        setNotice(`${keyLabel(key)} is already assigned to ${taken.label}. Choose another key.`);
        return;
      }
      setAssigned((prev) => ({ ...prev, [move.command]: key }));
      void returnAndContinue(index + 1);
    },
    [index, returnAndContinue],
  );

  // Capture the key while waiting for the user's choice.
  useEffect(() => {
    if (phase !== "waiting") return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
      if (["Shift", "Control", "Alt", "Meta", "CapsLock"].includes(event.key)) return;
      event.preventDefault();
      if (event.key === "Escape") {
        void abort();
        return;
      }
      assign(normalizeKey(event.key));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
    // abort is stable enough for this listener's lifetime
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, assign]);

  const start = async () => {
    abortedRef.current = false;
    setError(null);
    setNotice(null);
    setAssigned({});
    setPhase("starting");
    try {
      const result = await apiRequest<{ success: boolean; message: string; control_token?: string }>(
        baseUrl,
        fetchWithHeaders,
        "/move-arm",
        {
          method: "POST",
          action: "Start key mapping",
          body: {
            leader_port: "",
            follower_port: port,
            leader_config: "",
            follower_config: "",
            robot_type: "mecharm270",
            calibration_verified: true,
            interlock_confirmed: true,
          },
        },
      );
      if (!result.success || !result.control_token) throw new Error(result.message);
      tokenRef.current = result.control_token;
      heartbeatRef.current = setInterval(() => {
        void sessionFetch(`${baseUrl}/mecharm-teleop-heartbeat`, { method: "POST" }).catch(() => {});
      }, 1000);
      await performMove(0);
    } catch (failure) {
      await fail(failure);
    }
  };

  const abort = async () => {
    abortedRef.current = true;
    setPhase("stopping");
    await stopSession();
    setNotice("Key mapping cancelled; nothing was saved.");
    setPhase("idle");
  };

  const skip = () => {
    const move = CARTESIAN_MOVES[index];
    assign(currentKeymap[move.command]);
  };

  const save = () => {
    const keymap = { ...DEFAULT_KEYMAP, ...assigned } as MechArmKeymap;
    try {
      saveKeymap(keymap);
      setNotice("Key mapping saved. It applies to teleoperation and recording.");
      setPhase("idle");
      setAssigned({});
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  };

  const running = phase !== "idle" && phase !== "done";
  const isCustom = CARTESIAN_MOVES.some(({ command }) => currentKeymap[command] !== DEFAULT_KEYMAP[command]);
  const activeMove = CARTESIAN_MOVES[index];

  return (
    <Card className="bg-slate-800/60 border-slate-700 backdrop-blur-sm">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-slate-200">
          <Keyboard className="w-5 h-5 text-emerald-400" />
          Teleoperation key mapping
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-slate-400">
          The arm performs each end-effector move in turn ({STEPS_PER_MOVE} × 5 mm). Press the key you want for
          that move; the arm then returns to its start pose. The mapping is used on the teleoperation and
          recording pages (orientation mode uses the same keys).
        </p>

        <ul className="divide-y divide-slate-700 rounded-lg border border-slate-700">
          {CARTESIAN_MOVES.map((move, i) => {
            const active = running && i === index;
            const newKey = assigned[move.command];
            return (
              <li
                key={move.command}
                className={cn(
                  "flex items-center justify-between gap-3 px-3 py-2 text-sm",
                  active && "bg-emerald-500/10",
                )}
              >
                <span className="flex items-center gap-2">
                  {newKey ? (
                    <CheckCircle className="h-4 w-4 text-emerald-400" />
                  ) : active ? (
                    <Loader2 className="h-4 w-4 animate-spin text-emerald-400" />
                  ) : (
                    <Circle className="h-4 w-4 text-slate-600" />
                  )}
                  <span className="text-slate-200">{move.label}</span>
                  <span className="font-mono text-xs text-slate-500">{move.axis}</span>
                </span>
                <span className="flex items-center gap-2 font-mono text-xs">
                  <span className="text-slate-500">now</span>
                  <kbd className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 text-slate-300">
                    {keyLabel(currentKeymap[move.command])}
                  </kbd>
                  {newKey && (
                    <>
                      <span className="text-slate-500">→</span>
                      <kbd className="rounded border border-emerald-500 bg-emerald-500/20 px-1.5 py-0.5 text-emerald-200">
                        {keyLabel(newKey)}
                      </kbd>
                    </>
                  )}
                </span>
              </li>
            );
          })}
        </ul>

        {running && (
          <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-4 text-center" role="status" aria-live="polite">
            {phase === "waiting" ? (
              <>
                <p className="text-xs uppercase tracking-wider text-emerald-300">
                  Move {index + 1} of {CARTESIAN_MOVES.length}
                </p>
                <p className="mt-1 text-lg font-semibold text-white">
                  Press the key for <span className="text-emerald-300">{activeMove.label}</span> ({activeMove.axis})
                </p>
                <div className="mt-3 flex flex-wrap justify-center gap-2">
                  <Button size="sm" variant="outline" className="border-slate-600 bg-slate-800 text-slate-200" onClick={() => void returnAndContinue("repeat")}>
                    <RotateCcw className="mr-1 h-4 w-4" /> Show the move again
                  </Button>
                  <Button size="sm" variant="outline" className="border-slate-600 bg-slate-800 text-slate-200" onClick={skip}>
                    <SkipForward className="mr-1 h-4 w-4" /> Keep {keyLabel(currentKeymap[activeMove.command])}
                  </Button>
                </div>
              </>
            ) : (
              <p className="flex items-center justify-center gap-2 text-sm text-slate-200">
                <Loader2 className="h-4 w-4 animate-spin" />
                {phase === "starting" && "Connecting to the arm…"}
                {phase === "moving" && `Moving ${activeMove.label.toLowerCase()} (${activeMove.axis})… watch the arm`}
                {phase === "returning" && "Returning to the start pose…"}
                {phase === "stopping" && "Releasing the arm…"}
              </p>
            )}
          </div>
        )}

        {notice && <p className="text-sm text-amber-200">{notice}</p>}
        {error && <p className="text-sm text-red-300">{error}</p>}

        {phase === "idle" && (
          <>
            <label className="flex items-start gap-2 text-sm text-slate-200">
              <Checkbox checked={confirmed} onCheckedChange={(checked) => setConfirmed(checked === true)} />
              <span>
                The workspace is clear and I will watch the arm. It moves about {STEPS_PER_MOVE * 5} mm in each
                direction from its current pose.
              </span>
            </label>
            <div className="flex flex-wrap gap-2">
              <Button
                onClick={() => void start()}
                disabled={disabled || !confirmed || !port.trim()}
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
              >
                <Play className="mr-2 h-4 w-4" /> Map keys
              </Button>
              <Button
                variant="outline"
                disabled={!isCustom}
                onClick={() => {
                  resetKeymap();
                  setNotice("Key mapping reset to W S A D Q E.");
                }}
                className="border-slate-600 bg-slate-800 text-slate-200 hover:bg-slate-700"
              >
                <RotateCcw className="mr-2 h-4 w-4" /> Reset to default
              </Button>
            </div>
            {disabled && <p className="text-xs text-slate-500">Finish or cancel the calibration first.</p>}
          </>
        )}

        {running && phase !== "stopping" && (
          <Button variant="destructive" onClick={() => void abort()} className="w-full">
            <Square className="mr-2 h-4 w-4" /> Cancel (Esc)
          </Button>
        )}

        {phase === "done" && (
          <div className="flex flex-wrap gap-2">
            <Button onClick={save} className="bg-emerald-600 hover:bg-emerald-700 text-white">
              <Save className="mr-2 h-4 w-4" /> Save mapping
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setAssigned({});
                setPhase("idle");
                setNotice("Mapping discarded.");
              }}
              className="border-slate-600 bg-slate-800 text-slate-200 hover:bg-slate-700"
            >
              Discard
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default MechArmKeymapWizard;
