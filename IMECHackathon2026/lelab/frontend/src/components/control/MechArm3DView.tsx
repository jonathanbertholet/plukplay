import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { ColladaLoader } from "three/examples/jsm/loaders/ColladaLoader.js";
import URDFLoader, { type URDFRobot } from "urdf-loader";
import { Loader2, RotateCcw } from "lucide-react";

/**
 * Live 3D view of the MechArm270 M5 driven by measured joint angles.
 *
 * The model is a web copy of the course URDF (public/mecharm-urdf). Firmware
 * joint angles map 1:1 to the URDF joints in radians (checked against the
 * robot's own get_coords), so no offsets are applied.
 */

const URDF_JOINTS = [
  "joint1_to_base",
  "joint2_to_joint1",
  "joint3_to_joint2",
  "joint4_to_joint3",
  "joint5_to_joint4",
  "joint6_to_joint5",
];
const JOINT_CHILD_LINKS = ["link1", "link2", "link3", "link4", "link5", "link6"];
const LINK_COLORS: Record<string, number> = {
  base: 0x2a2f36,
  pump_box: 0x2a2f36,
  pump_head: 0x38bdf8,
};
const DEFAULT_LINK_COLOR = 0xd9dde3;
const HIGHLIGHT_COLOR = new THREE.Color(0x10b981);
const PUMP_GLOW_COLOR = new THREE.Color(0x38bdf8);
const NO_EMISSION = new THREE.Color(0x000000);

/** Meshes that belong to ``link`` itself, without descending into child links. */
const ownMeshes = (link: THREE.Object3D): THREE.Mesh[] => {
  const meshes: THREE.Mesh[] = [];
  const visit = (object: THREE.Object3D) => {
    if (object !== link && (object as { isURDFLink?: boolean }).isURDFLink) return;
    if (object instanceof THREE.Mesh) meshes.push(object);
    object.children.forEach(visit);
  };
  visit(link);
  return meshes;
};
const EASING_PER_SECOND = 10;
const CAMERA_HOME = new THREE.Vector3(0.55, 0.5, 0.6);
const TARGET_HOME = new THREE.Vector3(-0.03, 0.14, 0);

interface MechArm3DViewProps {
  /** Measured joint angles in degrees (joint 1..6), or null when unknown. */
  joints: (number | undefined)[] | null;
  /** 1-based joint whose link is highlighted. */
  selectedJoint?: number;
  /** Pump state, shown as a glow on the suction head. */
  pump?: boolean | null;
  className?: string;
}

const MechArm3DView = ({ joints, selectedJoint, pump, className }: MechArm3DViewProps) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const targetRef = useRef<number[] | null>(null);
  const selectedRef = useRef<number | undefined>(selectedJoint);
  const pumpRef = useRef<boolean | null | undefined>(pump);
  const resetViewRef = useRef<() => void>(() => {});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Latest props are read by the render loop through refs, so the scene is built once.
  useEffect(() => {
    if (joints && joints.length === 6 && joints.every((v) => typeof v === "number" && Number.isFinite(v))) {
      targetRef.current = (joints as number[]).map((deg) => THREE.MathUtils.degToRad(deg));
    }
  }, [joints]);
  useEffect(() => {
    selectedRef.current = selectedJoint;
  }, [selectedJoint]);
  useEffect(() => {
    pumpRef.current = pump;
  }, [pump]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 10);
    camera.position.copy(CAMERA_HOME);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(TARGET_HOME);
    controls.enableDamping = true;
    controls.minDistance = 0.2;
    controls.maxDistance = 2;
    controls.update();
    resetViewRef.current = () => {
      camera.position.copy(CAMERA_HOME);
      controls.target.copy(TARGET_HOME);
      controls.update();
    };

    scene.add(new THREE.HemisphereLight(0xffffff, 0x1f2937, 1.6));
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(0.6, 1.2, 0.8);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0x6ee7b7, 0.6);
    rim.position.set(-0.8, 0.5, -0.6);
    scene.add(rim);

    const grid = new THREE.GridHelper(0.8, 16, 0x334155, 0x1e293b);
    scene.add(grid);
    // Base-frame axes at the origin (three.js is y-up; robot +x red, +y green, +z blue).
    const axes = new THREE.AxesHelper(0.08);
    axes.rotation.x = -Math.PI / 2;
    axes.position.y = 0.0005;
    scene.add(axes);

    let robot: URDFRobot | null = null;
    const current = new Array(6).fill(0);
    let initialised = false;
    const linkMaterials = new Map<string, THREE.MeshStandardMaterial[]>();

    const manager = new THREE.LoadingManager();
    const loader = new URDFLoader(manager);
    const base = `${import.meta.env.BASE_URL}mecharm-urdf`.replace(/\/{2,}/g, "/");
    loader.packages = { mecharm: base };
    // The .dae vertices are raw millimetres and the URDF applies scale 0.001.
    // ColladaLoader would apply the file's millimetre unit a second time, so undo it.
    loader.loadMeshCb = (path, meshManager, done) => {
      new ColladaLoader(meshManager).load(
        path,
        (dae) => {
          if (!dae) {
            done(null as unknown as THREE.Object3D, new Error(`Could not parse ${path}`));
            return;
          }
          dae.scene.scale.set(1, 1, 1);
          done(dae.scene);
        },
        undefined,
        (err) => done(null as unknown as THREE.Object3D, err as Error),
      );
    };
    let disposed = false;
    loader.load(
      `${base}/mecharm_270_m5.urdf`,
      (loaded) => {
        if (disposed) return;
        robot = loaded;
        // URDF is z-up; three.js is y-up.
        robot.rotation.x = -Math.PI / 2;
        scene.add(robot);
      },
      undefined,
      (error) => {
        if (!disposed) setLoadError(error instanceof Error ? error.message : String(error));
      },
    );
    // Meshes load asynchronously after the URDF; style them once the manager is idle.
    manager.onLoad = () => {
      if (disposed || !robot) return;
      Object.entries(robot.links).forEach(([name, link]) => {
        const materials = ownMeshes(link).map((mesh) => {
          const material = new THREE.MeshStandardMaterial({
            color: LINK_COLORS[name] ?? DEFAULT_LINK_COLOR,
            metalness: 0.15,
            roughness: 0.55,
          });
          (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).forEach((m) => m.dispose());
          mesh.material = material;
          return material;
        });
        linkMaterials.set(name, materials);
      });
      setLoading(false);
    };

    const resize = () => {
      const { clientWidth, clientHeight } = container;
      if (!clientWidth || !clientHeight) return;
      renderer.setSize(clientWidth, clientHeight, false);
      camera.aspect = clientWidth / clientHeight;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(container);
    resize();

    const clock = new THREE.Clock();
    let frame = 0;
    const animate = () => {
      frame = requestAnimationFrame(animate);
      const dt = Math.min(clock.getDelta(), 0.1);
      const target = targetRef.current;
      if (robot && target) {
        const alpha = initialised ? 1 - Math.exp(-EASING_PER_SECOND * dt) : 1;
        initialised = true;
        URDF_JOINTS.forEach((name, index) => {
          current[index] += (target[index] - current[index]) * alpha;
          robot!.setJointValue(name, current[index]);
        });
      }
      // Highlight the selected joint's link and show the pump state.
      linkMaterials.forEach((materials, name) => {
        const highlighted = JOINT_CHILD_LINKS[(selectedRef.current ?? 0) - 1] === name;
        const pumpOn = name === "pump_head" && !!pumpRef.current;
        materials.forEach((material) => {
          material.emissive.copy(highlighted ? HIGHLIGHT_COLOR : pumpOn ? PUMP_GLOW_COLOR : NO_EMISSION);
          material.emissiveIntensity = highlighted ? 0.35 : pumpOn ? 0.6 : 0;
        });
      });
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      observer.disconnect();
      controls.dispose();
      scene.traverse((object) => {
        if (object instanceof THREE.Mesh) {
          object.geometry?.dispose();
          const materials = Array.isArray(object.material) ? object.material : [object.material];
          materials.forEach((material) => material?.dispose());
        }
      });
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, []);

  return (
    <div className={`relative overflow-hidden rounded-lg bg-gradient-to-b from-gray-900 to-gray-950 ${className ?? ""}`}>
      <div ref={containerRef} className="absolute inset-0 [&>canvas]:h-full [&>canvas]:w-full" />
      {(loading || loadError) && (
        <div className="absolute inset-0 flex items-center justify-center gap-2 text-sm text-gray-400">
          {loadError ? (
            <span className="text-amber-300">3D model unavailable: {loadError}</span>
          ) : (
            <>
              <Loader2 className="h-4 w-4 animate-spin" /> Loading 3D model…
            </>
          )}
        </div>
      )}
      {!joints && !loading && !loadError && (
        <div className="pointer-events-none absolute bottom-2 left-2 rounded bg-black/60 px-2 py-1 text-xs text-gray-400">
          Waiting for joint readings
        </div>
      )}
      <button
        type="button"
        onClick={() => resetViewRef.current()}
        className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-md border border-gray-700 bg-black/60 px-2 py-1 text-xs text-gray-300 hover:bg-gray-800"
        aria-label="Reset 3D view"
      >
        <RotateCcw className="h-3 w-3" /> View
      </button>
      <div className="pointer-events-none absolute bottom-2 right-2 text-[10px] text-gray-500">
        Drag to orbit · scroll to zoom
      </div>
    </div>
  );
};

export default MechArm3DView;
