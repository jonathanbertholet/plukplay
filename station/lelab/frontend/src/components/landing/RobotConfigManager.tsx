import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";
import { RobotRecord } from "@/hooks/useRobots";
import RobotTile from "./RobotTile";
import { Checkbox } from "@/components/ui/checkbox";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

interface RobotConfigManagerProps {
  selectedName: string | null;
  selectedRecord: RobotRecord | null;
  availableNames: string[];
  isLoading: boolean;
  selectRobot: (name: string) => void;
  createRobot: (name: string) => Promise<boolean>;
  deleteRobot: (name: string) => Promise<boolean>;
}

const RobotConfigManager: React.FC<RobotConfigManagerProps> = ({
  selectedName,
  selectedRecord,
  availableNames,
  isLoading,
  selectRobot,
  createRobot,
  deleteRobot,
}) => {
  const navigate = useNavigate();
  const { baseUrl, fetchWithHeaders } = useApi();
  const { toast } = useToast();
  const [pendingMechArm, setPendingMechArm] = useState<RobotRecord | null>(null);
  const [interlockConfirmed, setInterlockConfirmed] = useState(false);
  const [starting, setStarting] = useState(false);

  const handleConfigure = (name: string) => {
    navigate("/calibration", { state: { robot_name: name } });
  };

  const startTeleop = async (robot: RobotRecord) => {
    setStarting(true);
    try {
      const res = await fetchWithHeaders(`${baseUrl}/move-arm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          robot_type: robot.robot_type,
          calibration_verified: robot.calibration_verified,
          interlock_confirmed: robot.robot_type === "mecharm270" && interlockConfirmed,
          leader_port: robot.leader_port,
          follower_port: robot.follower_port,
          leader_config: robot.leader_config,
          follower_config: robot.follower_config,
        }),
      });
      const data = await res.json();
      // The backend returns HTTP 200 with `{ success: false }` for logical
      // failures (arm not connected, already active), so gate on `data.success`
      // — not just `res.ok` — or we'd navigate to an empty teleop screen.
      if (res.ok && data.success) {
        toast({
          title: "Teleoperation Started",
          description: data.message || `Started teleoperation for ${robot.name}.`,
        });
        navigate(
          robot.robot_type === "mecharm270" ? "/mecharm-teleoperation" : "/teleoperation",
          { state: { control_token: data.control_token } }
        );
      } else {
        toast({
          title: "Error Starting Teleoperation",
          description: data.message || (typeof data.detail === "string" ? data.detail : "Failed to start."),
          variant: "destructive",
        });
      }
    } catch (e) {
      toast({
        title: "Connection Error",
        description: "Could not connect to the backend server.",
        variant: "destructive",
      });
    } finally {
      setStarting(false);
    }
  };

  const handleTeleop = (robot: RobotRecord) => {
    if (starting) return;
    if (robot.robot_type === "mecharm270") {
      setInterlockConfirmed(false);
      setPendingMechArm(robot);
    } else {
      void startTeleop(robot);
    }
  };

  return (
    <>
    <RobotTile
      robot={selectedRecord}
      selectedName={selectedName}
      availableNames={availableNames}
      isLoading={isLoading}
      onSelect={selectRobot}
      onCreateNew={createRobot}
      onConfigure={handleConfigure}
      onTeleop={handleTeleop}
      onDelete={deleteRobot}
    />
    <AlertDialog open={pendingMechArm !== null} onOpenChange={(open) => {
      if (!open && !starting) setPendingMechArm(null);
    }}>
      <AlertDialogContent className="bg-gray-900 border-gray-700 text-white">
        <AlertDialogHeader>
          <AlertDialogTitle>Start experimental MechArm teleoperation?</AlertDialogTitle>
          <AlertDialogDescription className="text-gray-300">
            No dataset will be recorded. Software stop is not a physical emergency
            stop. The pump is commanded off at start and shutdown, which may
            release an object. Keep physical emergency power isolation available.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <label className="flex items-start gap-2 text-sm">
          <Checkbox checked={interlockConfirmed} onCheckedChange={(checked) =>
            setInterlockConfirmed(checked === true)
          } />
          I verified calibration, the working interlocked barrier and safe landing area.
        </label>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={starting}>Cancel</AlertDialogCancel>
          <AlertDialogAction disabled={!interlockConfirmed || starting} onClick={(event) => {
            event.preventDefault();
            if (pendingMechArm) void startTeleop(pendingMechArm);
          }}>
            {starting ? "Connecting..." : "Start teleoperation"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
    </>
  );
};

export default RobotConfigManager;
