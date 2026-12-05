import { useState } from "react";

export const stationCameraStreamUrl = import.meta.env.VITE_LELAB_CAMERA_STREAM_URL?.trim();

export function StationCameraImage() {
  const [unavailable, setUnavailable] = useState(false);

  if (!stationCameraStreamUrl) return null;
  if (unavailable) {
    return (
      <p role="status" className="flex h-full items-center justify-center text-sm text-gray-400">
        Camera preview unavailable.
      </p>
    );
  }

  return (
    <img
      className="block h-full w-full object-contain"
      src={stationCameraStreamUrl}
      alt="Live view of the MechArm station"
      referrerPolicy="no-referrer"
      onError={() => setUnavailable(true)}
    />
  );
}

export default function StationCameraFeed() {
  if (!stationCameraStreamUrl) return null;

  return (
    <section className="space-y-2 rounded-xl border border-gray-800 bg-gray-900/70 p-3">
      <header className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-gray-200">Station camera</h2>
        <a
          className="text-xs text-gray-400 underline underline-offset-2 hover:text-white"
          href={stationCameraStreamUrl}
          target="_blank"
          rel="noreferrer"
        >
          Open feed
        </a>
      </header>
      <div className="aspect-video overflow-hidden rounded-md bg-black">
        <StationCameraImage />
      </div>
    </section>
  );
}
