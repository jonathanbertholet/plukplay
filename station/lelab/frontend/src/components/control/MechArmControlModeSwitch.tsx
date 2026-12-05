import { useEffect, useRef, useState } from "react";
import { Hand, Keyboard } from "lucide-react";
import { cn } from "@/lib/utils";

export type MechArmControlMode = "teleop" | "hand";

interface MechArmControlModeSwitchProps {
  value: MechArmControlMode;
  onChange: (mode: MechArmControlMode) => void;
  disabled?: boolean;
  /** Ask for a second click before switching to hand guiding (the arm goes limp). */
  confirmHand?: boolean;
  className?: string;
}

const OPTIONS: { mode: MechArmControlMode; label: string; icon: typeof Hand }[] = [
  { mode: "teleop", label: "Teleoperation", icon: Keyboard },
  { mode: "hand", label: "Hand guiding", icon: Hand },
];

const DESCRIPTIONS: Record<MechArmControlMode, string> = {
  teleop:
    "Servos enforced. Drive the arm with the keyboard; the recorded action is the commanded joint target.",
  hand:
    "Servos released. Move the arm by hand; the recorded action is the measured joint position. The pump (P) still works.",
};

/** Choose how the MechArm is manipulated while recording a dataset. */
const MechArmControlModeSwitch = ({
  value,
  onChange,
  disabled = false,
  confirmHand = false,
  className,
}: MechArmControlModeSwitchProps) => {
  const [confirming, setConfirming] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>();

  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (value === "hand") setConfirming(false);
  }, [value]);

  const select = (mode: MechArmControlMode) => {
    if (mode === value) return;
    if (mode === "hand" && confirmHand && !confirming) {
      setConfirming(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setConfirming(false), 4000);
      return;
    }
    clearTimeout(timer.current);
    setConfirming(false);
    onChange(mode);
  };

  return (
    <div className={cn("space-y-2", className)}>
      <div
        role="radiogroup"
        aria-label="MechArm control mode"
        className="grid grid-cols-2 rounded-lg border border-gray-700 bg-gray-950 p-1 text-sm"
      >
        {OPTIONS.map(({ mode, label, icon: Icon }) => {
          const selected = value === mode;
          const pendingConfirm = mode === "hand" && confirming;
          return (
            <button
              key={mode}
              type="button"
              role="radio"
              aria-checked={selected}
              disabled={disabled}
              onClick={() => select(mode)}
              className={cn(
                "flex items-center justify-center gap-2 rounded-md px-2 py-1.5 font-medium transition",
                "disabled:pointer-events-none disabled:opacity-40",
                selected
                  ? mode === "hand"
                    ? "bg-amber-400 text-black shadow"
                    : "bg-emerald-500 text-black shadow"
                  : pendingConfirm
                    ? "animate-pulse bg-red-600 text-white"
                    : "text-gray-400 hover:text-white",
              )}
            >
              <Icon className="h-4 w-4" />
              {pendingConfirm ? "Arm goes limp — click again" : label}
            </button>
          );
        })}
      </div>
      <p className={cn("text-xs", value === "hand" ? "text-amber-200" : "text-gray-400")}>
        {DESCRIPTIONS[value]}
      </p>
    </div>
  );
};

export default MechArmControlModeSwitch;
