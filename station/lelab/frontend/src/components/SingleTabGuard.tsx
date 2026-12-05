import { useEffect, useRef, useState, ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { Button } from "@/components/ui/button";

const CONTROL_LOCK = "lelab-robot-control";
type Ownership = "checking" | "primary" | "blocked";

const SingleTabGuard = ({ children }: { children: ReactNode }) => {
  const { pathname, key, state } = useLocation();
  const [endedLocation, setEndedLocation] = useState<string | null>(null);
  const needsControl = /^\/(?:teleoperation|mecharm-teleoperation|recording)(?:\/|$)/.test(pathname)
    && endedLocation !== key
    && (pathname !== "/mecharm-teleoperation" || !!state?.control_token);
  const [lease, setLease] = useState<{ required: boolean; state: Ownership }>({ required: false, state: "checking" });
  const takeOverRef = useRef<() => void>(() => {});

  useEffect(() => {
    const ended = () => setEndedLocation(key);
    window.addEventListener("lelab:control-session-ended", ended);
    return () => window.removeEventListener("lelab:control-session-ended", ended);
  }, [key]);

  useEffect(() => {
    if (!needsControl || !navigator.locks) {
      // The backend still enforces session ownership on browsers without Web Locks.
      setLease({ required: needsControl, state: "primary" });
      return;
    }
    let disposed = false;
    let generation = 0;
    let ownership: Ownership = "checking";
    let release: (() => void) | null = null;
    const update = (state: Ownership) => {
      ownership = state;
      if (!disposed) setLease({ required: true, state });
    };
    const acquire = (steal = false) => {
      const attempt = ++generation;
      release?.();
      release = null;
      void navigator.locks.request(
        CONTROL_LOCK,
        steal ? { mode: "exclusive", steal: true } : { mode: "exclusive", ifAvailable: true },
        async (lock) => {
          if (disposed || attempt !== generation) return;
          if (!lock) {
            update("blocked");
            return;
          }
          update("primary");
          await new Promise<void>((resolve) => { release = resolve; });
          if (!disposed && attempt === generation) update("blocked");
        },
      ).catch(() => {
        // A takeover rejects the previous holder's request. Unmounting the
        // controls also removes key handlers and runs their session cleanup.
        if (!disposed && attempt === generation) {
          release?.();
          release = null;
          update("blocked");
        }
      });
    };
    takeOverRef.current = () => acquire(true);
    acquire();
    const regainIfFree = () => {
      if (ownership !== "primary" && document.visibilityState === "visible") acquire();
    };
    const interval = setInterval(() => {
      regainIfFree();
    }, 2000);
    const onPageHide = () => {
      ++generation;
      release?.();
      release = null;
      update("blocked");
    };
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("pageshow", regainIfFree);
    window.addEventListener("focus", regainIfFree);
    document.addEventListener("visibilitychange", regainIfFree);
    return () => {
      disposed = true;
      ++generation;
      clearInterval(interval);
      release?.();
      takeOverRef.current = () => {};
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("pageshow", regainIfFree);
      window.removeEventListener("focus", regainIfFree);
      document.removeEventListener("visibilitychange", regainIfFree);
    };
  }, [needsControl]);

  const ownership = lease.required === needsControl ? lease.state : "checking";
  if (!needsControl || ownership === "primary") return <>{children}</>;

  return (
    <>
      {ownership === "checking" ? (
        <div className="min-h-screen flex items-center justify-center bg-black text-gray-300" role="status">
          Preparing robot controls…
        </div>
      ) : (
        <div
          className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/80 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
        >
          <div className="mx-4 max-w-md space-y-4 rounded-lg border bg-background p-6 text-center shadow-lg">
            <h2 className="text-lg font-semibold">
              Robot controls are open in another tab
            </h2>
            <p className="text-sm text-muted-foreground">
              You can browse the dashboard in multiple tabs. One tab at a time
              owns robot controls. Taking over ends the other tab's control
              session; start a new session here afterwards.
            </p>
            <Button onClick={() => takeOverRef.current()}>Use this tab</Button>
          </div>
        </div>
      )}
    </>
  );
};

export default SingleTabGuard;
