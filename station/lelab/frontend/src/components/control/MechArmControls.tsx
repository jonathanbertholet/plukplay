import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  Gauge,
  Lock,
  Minus,
  Move3d,
  Plus,
  Rotate3d,
  SlidersHorizontal,
  Unlock,
  Wind,
} from "lucide-react";
import { Box } from "lucide-react";
import { cn } from "@/lib/utils";
import { keyLabel, normalizeKey, useMechArmKeymap } from "@/lib/mecharmKeymap";
import MechArm3DView from "./MechArm3DView";

export type MechArmCartesianKey = "w" | "a" | "s" | "d" | "q" | "e";
export type MechArmOrientationCommand = `r${"x" | "y" | "z"}${"+" | "-"}`;
export type MechArmCommand =
  | "p"
  | "release"
  | "focus"
  | "faster"
  | "slower"
  | "mode-teleop"
  | "mode-hand"
  | MechArmCartesianKey
  | MechArmOrientationCommand
  | `joint${number}${"+" | "-"}`;
export type MechArmCartesianMode = "position" | "orientation";

interface MechArmControlsProps {
  active: boolean;
  pending: boolean;
  onCommand: (command: MechArmCommand) => void;
  pump: boolean | null | undefined;
  error?: string | null;
  /** Enable WASD/QE end-effector steps (keyboard + keypad). */
  cartesian?: boolean;
  /** Show release / enforce all servos buttons. */
  servoControls?: boolean;
  servosReleased?: boolean;
  /** Allow repeated clicks while a command is in flight and hold-to-repeat keys. */
  repeat?: boolean;
  /** Show Z/X step-size controls; ``stepScale`` is the robot's current multiplier. */
  stepControls?: boolean;
  stepScale?: number | null;
  /** Measured joint angles (``joint1.pos`` ...), shown as gauges when given. */
  observation?: Record<string, number> | null;
  /** Show a live 3D model of the arm driven by ``observation``. */
  show3d?: boolean;
  /** Extra panels for the left column, under the live model (e.g. camera feeds). */
  leftExtra?: ReactNode;
  /** Extra panel at the top of the middle (controls) column. */
  middleTop?: ReactNode;
}

const REPEAT_INTERVAL_MS = 120;
const FLASH_MS = 180;
const STEP_SCALES = [0.25, 0.5, 1, 2, 3];
const JOINT_LIMITS: [number, number][] = [
  [-160, 160],
  [-75, 90],
  [-175, 45],
  [-155, 155],
  [-100, 100],
  [-180, 180],
];
const JOINT_NAMES = ["Base", "Shoulder", "Elbow", "Wrist roll", "Wrist pitch", "Tool roll"];

const KEYPAD_ROWS: MechArmCartesianKey[][] = [
  ["q", "w", "e"],
  ["a", "s", "d"],
];
const CARTESIAN_LABELS: Record<MechArmCartesianMode, Record<MechArmCartesianKey, string>> = {
  position: { w: "Forward", s: "Back", a: "Left", d: "Right", q: "Up", e: "Down" },
  orientation: {
    w: "Tilt fwd",
    s: "Tilt back",
    a: "Tilt left",
    d: "Tilt right",
    q: "Turn CCW",
    e: "Turn CW",
  },
};
// Base-frame rotations chosen so that, with the tool pointing down, the tip
// tilts the way the key moves it in position mode (W = +x, A = +y) and
// Q/E turn it counter-clockwise / clockwise seen from above.
const ORIENTATION_COMMANDS: Record<MechArmCartesianKey, MechArmOrientationCommand> = {
  w: "ry-",
  s: "ry+",
  a: "rx+",
  d: "rx-",
  q: "rz+",
  e: "rz-",
};

const formatStep = (value: number) => Number(value.toFixed(2)).toString();

export const Kbd = ({ children, className }: { children: ReactNode; className?: string }) => (
  <kbd
    className={cn(
      "inline-flex min-w-[1.5rem] items-center justify-center rounded border border-gray-600",
      "bg-gray-800 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-gray-200",
      className,
    )}
  >
    {children}
  </kbd>
);

export const Panel = ({
  title,
  icon,
  aside,
  children,
  className,
}: {
  title: string;
  icon: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
}) => (
  <section className={cn("flex flex-col rounded-xl border border-gray-800 bg-gray-900/70 p-4 shadow-sm", className)}>
    <header className="mb-3 flex items-center justify-between gap-2">
      <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-gray-300">
        <span className="text-emerald-400">{icon}</span>
        {title}
      </h2>
      {aside}
    </header>
    {children}
  </section>
);

const MechArmControls = ({
  active,
  pending,
  onCommand,
  pump,
  error,
  cartesian = false,
  servoControls = false,
  servosReleased = false,
  repeat = false,
  stepControls = false,
  stepScale = null,
  observation = null,
  show3d = false,
  leftExtra = null,
  middleTop = null,
}: MechArmControlsProps) => {
  const lastRepeat = useRef(0);
  const keymap = useMechArmKeymap();
  const [joint, setJoint] = useState(1);
  const [mode, setMode] = useState<MechArmCartesianMode>("position");
  const [flash, setFlash] = useState<string | null>(null);
  const flashTimer = useRef<ReturnType<typeof setTimeout>>();
  const [confirmRelease, setConfirmRelease] = useState(false);
  const confirmTimer = useRef<ReturnType<typeof setTimeout>>();
  const scale = stepControls && stepScale ? stepScale : 1;

  useEffect(
    () => () => {
      clearTimeout(confirmTimer.current);
      clearTimeout(flashTimer.current);
    },
    [],
  );

  /** Send a command and briefly highlight the control that issued it. */
  const send = useCallback(
    (command: MechArmCommand, flashId: string = command) => {
      onCommand(command);
      setFlash(flashId);
      clearTimeout(flashTimer.current);
      flashTimer.current = setTimeout(() => setFlash(null), FLASH_MS);
    },
    [onCommand],
  );

  const cartesianCommand = (key: MechArmCartesianKey): MechArmCommand =>
    mode === "orientation" ? ORIENTATION_COMMANDS[key] : key;

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        !active || document.hidden || event.ctrlKey || event.metaKey || event.altKey ||
        target?.closest("input, textarea, select, [contenteditable=true]")
      ) return;
      if (/^[1-6]$/.test(event.key)) {
        event.preventDefault();
        setJoint(Number(event.key));
        return;
      }
      const key = event.key.toLowerCase();
      if (stepControls && (key === "z" || key === "x")) {
        event.preventDefault();
        if (!event.repeat && !pending) send(key === "z" ? "slower" : "faster");
        return;
      }
      if (cartesian && key === "r") {
        event.preventDefault();
        if (!event.repeat) setMode((m) => (m === "position" ? "orientation" : "position"));
        return;
      }
      // WASD-style moves go through the user's key mapping (set in Calibration).
      const mappedCommand = cartesian
        ? (Object.entries(keymap).find(([, mapped]) => mapped === normalizeKey(event.key))?.[0] as
            | MechArmCartesianKey
            | undefined)
        : undefined;
      const isCartesian = mappedCommand !== undefined;
      const direction = key === "+" || key === "=" ? "+" : key === "-" ? "-" : null;
      if (key !== "p" && direction === null && !isCartesian) return;
      event.preventDefault();
      if (pending) return;
      if (event.repeat) {
        if (!repeat || key === "p") return;
        const now = performance.now();
        if (now - lastRepeat.current < REPEAT_INTERVAL_MS) return;
        lastRepeat.current = now;
      }
      if (key === "p") send("p");
      else if (isCartesian) {
        const cartesianKey = mappedCommand as MechArmCartesianKey;
        send(
          mode === "orientation" ? ORIENTATION_COMMANDS[cartesianKey] : cartesianKey,
          `key-${cartesianKey}`,
        );
      } else if (direction !== null) send(`joint${joint}${direction}`);
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [active, pending, joint, send, cartesian, repeat, mode, stepControls, keymap]);

  const motionDisabled = !active || pending || servosReleased;
  const flashing = (id: string) => flash === id;

  const handleRelease = () => {
    if (!confirmRelease) {
      setConfirmRelease(true);
      clearTimeout(confirmTimer.current);
      confirmTimer.current = setTimeout(() => setConfirmRelease(false), 4000);
      return;
    }
    clearTimeout(confirmTimer.current);
    setConfirmRelease(false);
    send("release");
  };

  const iconButton =
    "inline-flex h-9 w-9 items-center justify-center rounded-lg border border-gray-700 bg-gray-800 " +
    "text-gray-100 transition hover:border-emerald-500/60 hover:bg-gray-700 active:scale-95 " +
    "disabled:pointer-events-none disabled:opacity-40";
  const flashRing = "ring-2 ring-emerald-400/60";

  const endEffectorPanel = cartesian && (
    <Panel
      title="End effector"
      className="flex-1"
      icon={mode === "position" ? <Move3d className="h-4 w-4" /> : <Rotate3d className="h-4 w-4" />}
      aside={
        <span className="text-xs text-gray-500">
          <Kbd>R</Kbd> switch mode
        </span>
      }
    >
      <div
        role="radiogroup"
        aria-label="WASD mode"
        className="mb-4 grid grid-cols-2 rounded-lg border border-gray-700 bg-gray-950 p-1 text-sm"
      >
        {(["position", "orientation"] as const).map((value) => (
          <button
            key={value}
            role="radio"
            aria-checked={mode === value}
            disabled={!active}
            onClick={() => setMode(value)}
            className={cn(
              "flex items-center justify-center gap-2 rounded-md py-1.5 font-medium transition",
              "disabled:pointer-events-none disabled:opacity-40",
              mode === value ? "bg-emerald-500 text-black shadow" : "text-gray-400 hover:text-white",
            )}
          >
            {value === "position" ? <Move3d className="h-4 w-4" /> : <Rotate3d className="h-4 w-4" />}
            {value === "position" ? "Position" : "Orientation"}
          </button>
        ))}
      </div>
      <div className="flex flex-1 items-center">
      <div className="mx-auto grid w-full max-w-xs grid-cols-3 gap-2">
        {KEYPAD_ROWS.flat().map((key) => (
          <button
            key={key}
            disabled={motionDisabled}
            onClick={() => send(cartesianCommand(key), `key-${key}`)}
            className={cn(
              "flex aspect-[5/4] flex-col items-center justify-center rounded-xl border text-center transition",
              "border-gray-700 bg-gray-800 hover:border-emerald-500/60 hover:bg-gray-700 active:scale-95",
              "disabled:pointer-events-none disabled:opacity-40",
              flashing(`key-${key}`) && "border-emerald-400 bg-emerald-500/20 ring-2 ring-emerald-400/60",
            )}
          >
            <span className="font-mono text-xl font-bold text-white">{keyLabel(keymap[key])}</span>
            <span className="text-[11px] leading-tight text-gray-400">{CARTESIAN_LABELS[mode][key]}</span>
          </button>
        ))}
      </div>
      </div>
      <p className="mt-3 text-center text-xs text-gray-400">
        {mode === "position"
          ? `${formatStep(5 * scale)} mm per press in the robot base frame · tool keeps pointing the same way`
          : `${formatStep(3 * scale)}° per press about the base axes · flange stays in place`}
      </p>
    </Panel>
  );

  const stepIndex = stepScale == null ? -1 : STEP_SCALES.indexOf(stepScale);
  const stepPanel = stepControls && (
    <Panel
      title="Step size"
      icon={<Gauge className="h-4 w-4" />}
      aside={
        <span className="font-mono text-lg font-bold text-emerald-400">
          ×{stepScale == null ? "?" : formatStep(stepScale)}
        </span>
      }
    >
      <div className="flex items-center gap-3">
        <button
          aria-label="Smaller steps (Z)"
          disabled={!active || stepIndex === 0}
          onClick={() => send("slower")}
          className={cn(iconButton, flashing("slower") && flashRing)}
        >
          <Minus className="h-4 w-4" />
        </button>
        <div className="flex h-7 flex-1 items-end gap-1.5" aria-hidden>
          {STEP_SCALES.map((value, index) => (
            <div
              key={value}
              className={cn(
                "flex-1 rounded-sm transition-colors",
                index <= stepIndex ? "bg-emerald-500" : "bg-gray-700",
              )}
              style={{ height: `${8 + index * 5}px` }}
            />
          ))}
        </div>
        <button
          aria-label="Bigger steps (X)"
          disabled={!active || stepIndex === STEP_SCALES.length - 1}
          onClick={() => send("faster")}
          className={cn(iconButton, flashing("faster") && flashRing)}
        >
          <Plus className="h-4 w-4" />
        </button>
      </div>
      <div className="mt-3 grid grid-cols-3 gap-2 text-center text-xs">
        {[
          ["Joint", `${formatStep(scale)}°`],
          ["Move", `${formatStep(5 * scale)} mm`],
          ["Rotate", `${formatStep(3 * scale)}°`],
        ].map(([label, value]) => (
          <div key={label} className="rounded-md bg-gray-950 py-1.5">
            <div className="text-gray-500">{label}</div>
            <div className="font-mono font-semibold text-gray-100">{value}</div>
          </div>
        ))}
      </div>
      <p className="mt-2 text-center text-xs text-gray-500">
        <Kbd>Z</Kbd> smaller · <Kbd>X</Kbd> bigger · servo speed scales too
      </p>
    </Panel>
  );

  const jointPanel = (
    <Panel
      title="Joints · sensors"
      className="flex-1"
      icon={<SlidersHorizontal className="h-4 w-4" />}
      aside={
        <span className="text-xs text-gray-500">
          <Kbd>1</Kbd>–<Kbd>6</Kbd> select · <Kbd>−</Kbd> <Kbd>+</Kbd> step
        </span>
      }
    >
      <ul className="space-y-1.5">
        {JOINT_LIMITS.map(([lower, upper], index) => {
          const id = index + 1;
          const value = observation?.[`joint${id}.pos`];
          const selected = joint === id;
          const fraction = value == null ? null : (value - lower) / (upper - lower);
          const zero = (0 - lower) / (upper - lower);
          const nearLimit = fraction != null && (fraction < 0.05 || fraction > 0.95);
          return (
            <li
              key={id}
              onClick={() => setJoint(id)}
              className={cn(
                "grid cursor-pointer grid-cols-[2rem_1fr_auto] items-center gap-3 rounded-lg border px-2 py-1.5 transition",
                selected ? "border-emerald-500/60 bg-emerald-500/10" : "border-transparent hover:bg-gray-800/60",
              )}
            >
              <span
                className={cn(
                  "flex h-7 w-7 items-center justify-center rounded-md font-mono text-sm font-bold",
                  selected ? "bg-emerald-500 text-black" : "bg-gray-800 text-gray-300",
                )}
              >
                {id}
              </span>
              <div className="min-w-0">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="truncate text-xs text-gray-400">{JOINT_NAMES[index]}</span>
                  <span
                    className={cn("font-mono text-sm tabular-nums", nearLimit ? "text-amber-300" : "text-gray-100")}
                    title={nearLimit ? "Close to the joint limit" : undefined}
                  >
                    {value == null ? "--" : `${value.toFixed(1)}°`}
                  </span>
                </div>
                <div className="relative mt-1 h-1.5 rounded-full bg-gray-800">
                  <div className="absolute -top-0.5 h-2.5 w-px bg-gray-600" style={{ left: `${zero * 100}%` }} />
                  {fraction != null && (
                    <div
                      className={cn(
                        "absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-gray-950",
                        "transition-[left] duration-300",
                        nearLimit ? "bg-amber-400" : "bg-emerald-400",
                      )}
                      style={{ left: `${Math.min(1, Math.max(0, fraction)) * 100}%` }}
                    />
                  )}
                </div>
              </div>
              <div className="flex gap-1" onClick={(event) => event.stopPropagation()}>
                {(["-", "+"] as const).map((sign) => (
                  <button
                    key={sign}
                    aria-label={`Joint ${id} ${sign === "+" ? "plus" : "minus"}`}
                    disabled={motionDisabled}
                    onClick={() => {
                      setJoint(id);
                      send(`joint${id}${sign}`);
                    }}
                    className={cn(iconButton, "h-8 w-8", flashing(`joint${id}${sign}`) && flashRing)}
                  >
                    {sign === "+" ? <Plus className="h-3.5 w-3.5" /> : <Minus className="h-3.5 w-3.5" />}
                  </button>
                ))}
              </div>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-xs text-gray-500">
        {formatStep(scale)}° per press{repeat ? " · click repeatedly or hold a key" : " · one step per press"}.
        Small steps may sit in the servo deadband; check the measured angle.
      </p>
    </Panel>
  );

  const toolPanel = (
    <Panel title={servoControls ? "Tool & servos" : "Tool"} icon={<Wind className="h-4 w-4" />}>
      <button
        disabled={!active || pending}
        onClick={() => send("p")}
        aria-pressed={!!pump}
        className={cn(
          "flex w-full items-center justify-between gap-3 rounded-lg border px-3 py-2 text-left transition",
          "disabled:pointer-events-none disabled:opacity-40",
          pump ? "border-sky-500/60 bg-sky-500/15" : "border-gray-700 bg-gray-800 hover:bg-gray-700",
          flashing("p") && "ring-2 ring-sky-400/60",
        )}
      >
        <span className="flex items-center gap-2">
          <span className={cn("h-2.5 w-2.5 rounded-full", pump ? "animate-pulse bg-sky-400" : "bg-gray-600")} />
          <span className="text-sm font-medium">
            Suction pump {pump == null ? "unknown" : pump ? "on" : "off"}
          </span>
        </span>
        <Kbd>P</Kbd>
      </button>
      {servoControls && (
        <div className="mt-3 space-y-2">
          <div
            role="status"
            className={cn(
              "flex items-center gap-2 rounded-lg px-3 py-2 text-sm",
              servosReleased ? "bg-amber-500/15 text-amber-200" : "bg-gray-950 text-gray-300",
            )}
          >
            {servosReleased ? <Unlock className="h-4 w-4 shrink-0" /> : <Lock className="h-4 w-4 shrink-0 text-emerald-400" />}
            {servosReleased
              ? "Servos released — move the arm by hand. Support it before enforcing."
              : "Servos enforced — holding position."}
          </div>
          <div className="grid grid-cols-2 gap-2">
            <button
              disabled={!active || pending || servosReleased}
              onClick={handleRelease}
              className={cn(
                "rounded-lg border px-3 py-2 text-sm font-medium transition disabled:pointer-events-none disabled:opacity-40",
                confirmRelease
                  ? "animate-pulse border-red-500 bg-red-600 text-white"
                  : "border-red-500/40 bg-red-500/10 text-red-300 hover:bg-red-500/20",
              )}
            >
              {confirmRelease ? "Arm will drop — click again" : "Release all"}
            </button>
            <button
              disabled={!active || pending || !servosReleased}
              onClick={() => send("focus")}
              className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-sm font-medium text-emerald-300 transition hover:bg-emerald-500/20 disabled:pointer-events-none disabled:opacity-40"
            >
              Enforce all
            </button>
          </div>
        </div>
      )}
    </Panel>
  );

  const jointAngles = observation
    ? [1, 2, 3, 4, 5, 6].map((id) => observation[`joint${id}.pos`])
    : null;
  const viewerPanel = show3d && (
    <Panel
      title="Live model"
      className="flex-1"
      icon={<Box className="h-4 w-4" />}
      aside={<span className="text-xs text-gray-500">measured pose · selected joint in green</span>}
    >
      <MechArm3DView
        joints={jointAngles}
        selectedJoint={joint}
        pump={pump}
        className="min-h-80 flex-1"
      />
    </Panel>
  );

  const errorBanner = error && (
    <div
      role="alert"
      className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-left text-sm text-amber-200"
    >
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{error}</span>
    </div>
  );

  if (!cartesian && !stepControls) {
    // Compact layout, embedded in the recording page.
    return (
      <div className="mx-auto mb-3 grid max-w-3xl gap-3 text-left md:grid-cols-[3fr_2fr]">
        {errorBanner && <div className="md:col-span-2">{errorBanner}</div>}
        {jointPanel}
        {toolPanel}
      </div>
    );
  }

  return (
    <div className="space-y-4 text-left">
      {errorBanner}
      {/* Left: live model · middle: controls · right: sensors. Stacks in that order when narrow. */}
      {/* Columns stretch to equal height; the last-growing panel in each fills the space. */}
      <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)_minmax(0,1fr)]">
        {(viewerPanel || leftExtra) && (
          <div className="flex flex-col gap-4 lg:col-span-2 xl:col-span-1">
            {viewerPanel}
            {leftExtra}
          </div>
        )}
        <div className="flex flex-col gap-4">
          {middleTop}
          {endEffectorPanel}
          {stepPanel}
        </div>
        <div className="flex flex-col gap-4">
          {jointPanel}
          {toolPanel}
        </div>
      </div>
    </div>
  );
};

export default MechArmControls;
