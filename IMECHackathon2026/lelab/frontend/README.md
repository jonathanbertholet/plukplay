# LeLab frontend (MechArm270 station)

React + Vite + Tailwind web interface for this customised LeLab. The built
files in `dist/` are served by the LeLab backend at `http://localhost:8000`, so
**you don't need Node.js to use the app**: run `./launch.sh` from the project
root.

For setup, usage and the LeRobot guide, see the main
[README](../../README.md).

## Changing the interface

Node.js 18+ is only needed if you edit the frontend source (`src/`):

```bash
cd lelab/frontend
npm install          # first time
npm run dev          # development server with hot reload (talks to the backend on :8000)
npm run build        # rebuild dist/ — what ./launch.sh serves
```

Notable MechArm additions:
- `src/pages/MechArmTeleoperation.tsx` and `src/components/control/MechArmControls.tsx`
  (three-column teleoperation layout);
- `src/components/control/MechArm3DView.tsx` (live 3D model from `public/mecharm-urdf/`);
- `src/components/control/MechArmControlModeSwitch.tsx` (teleoperation / hand guiding);
- `src/components/calibration/MechArmKeymapWizard.tsx` and `src/lib/mecharmKeymap.ts`
  (key mapping).

Based on the upstream [LeLab Space](https://huggingface.co/spaces/lerobot/LeLab)
frontend.
