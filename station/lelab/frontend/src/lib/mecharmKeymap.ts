import { useEffect, useState } from "react";

/**
 * Keyboard mapping for the MechArm end-effector moves.
 *
 * The robot side always speaks the logical commands w/s/a/d/q/e (base-frame
 * +x/-x/+y/-y/+z/-z, or the matching rotations in orientation mode). This maps
 * each logical command to the physical key the user chose in Calibration.
 * Stored per browser in localStorage, so it applies to every lelab page.
 */

export type CartesianCommand = "w" | "s" | "a" | "d" | "q" | "e";
export type MechArmKeymap = Record<CartesianCommand, string>;

/** The predefined moves, in the order the calibration wizard performs them. */
export const CARTESIAN_MOVES: { command: CartesianCommand; label: string; axis: string; opposite: CartesianCommand }[] = [
  { command: "w", label: "Forward", axis: "+X", opposite: "s" },
  { command: "s", label: "Back", axis: "−X", opposite: "w" },
  { command: "a", label: "Left", axis: "+Y", opposite: "d" },
  { command: "d", label: "Right", axis: "−Y", opposite: "a" },
  { command: "q", label: "Up", axis: "+Z", opposite: "e" },
  { command: "e", label: "Down", axis: "−Z", opposite: "q" },
];

export const DEFAULT_KEYMAP: MechArmKeymap = { w: "w", s: "s", a: "a", d: "d", q: "q", e: "e" };

/** Keys already bound to other controls on the teleoperation / recording pages. */
export const RESERVED_KEYS: Record<string, string> = {
  Escape: "stop",
  " ": "end episode / next (recording)",
  ArrowLeft: "re-record (recording)",
  ArrowRight: "end episode / next (recording)",
  r: "position / orientation switch",
  p: "pump",
  z: "smaller steps",
  x: "bigger steps",
  "1": "joint select",
  "2": "joint select",
  "3": "joint select",
  "4": "joint select",
  "5": "joint select",
  "6": "joint select",
  "+": "joint step",
  "=": "joint step",
  "-": "joint step",
  Tab: "focus navigation",
  Enter: "buttons",
};

const STORAGE_KEY = "lelab.mecharm.keymap.v1";
const CHANGE_EVENT = "lelab:mecharm-keymap";

/** Normalise a KeyboardEvent.key: single characters are case-insensitive. */
export const normalizeKey = (key: string): string => (key.length === 1 ? key.toLowerCase() : key);

/** Human-readable label for a stored key. */
export const keyLabel = (key: string): string => {
  const names: Record<string, string> = {
    " ": "Space",
    ArrowUp: "↑",
    ArrowDown: "↓",
    ArrowLeft: "←",
    ArrowRight: "→",
    Escape: "Esc",
  };
  return names[key] ?? (key.length === 1 ? key.toUpperCase() : key);
};

const isValidKeymap = (value: unknown): value is MechArmKeymap => {
  if (!value || typeof value !== "object") return false;
  const map = value as Record<string, unknown>;
  const keys = CARTESIAN_MOVES.map(({ command }) => map[command]);
  return (
    keys.every((key) => typeof key === "string" && key.length > 0 && !(key in RESERVED_KEYS)) &&
    new Set(keys).size === keys.length
  );
};

export const loadKeymap = (): MechArmKeymap => {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (isValidKeymap(parsed)) return parsed;
    }
  } catch {
    // Storage unavailable or corrupt: fall back to the default.
  }
  return { ...DEFAULT_KEYMAP };
};

export const saveKeymap = (keymap: MechArmKeymap): void => {
  if (!isValidKeymap(keymap)) throw new Error("Invalid key mapping");
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(keymap));
  } catch {
    // Ignore: the mapping still applies for this page via the event below.
  }
  window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: keymap }));
};

export const resetKeymap = (): void => saveKeymap({ ...DEFAULT_KEYMAP });

/** Current keymap, updated live when it changes in this or another tab. */
export const useMechArmKeymap = (): MechArmKeymap => {
  const [keymap, setKeymap] = useState<MechArmKeymap>(loadKeymap);
  useEffect(() => {
    const refresh = () => setKeymap(loadKeymap());
    const onStorage = (event: StorageEvent) => {
      if (event.key === STORAGE_KEY) refresh();
    };
    window.addEventListener(CHANGE_EVENT, refresh);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(CHANGE_EVENT, refresh);
      window.removeEventListener("storage", onStorage);
    };
  }, []);
  return keymap;
};
