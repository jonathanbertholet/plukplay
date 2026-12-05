"""Configuration for the MechArm270 robot adapter."""

from dataclasses import dataclass, field

from lerobot.cameras.configs import CameraConfig
from lerobot.robots.config import RobotConfig


@RobotConfig.register_subclass("mecharm270")
@dataclass(kw_only=True)
class MechArm270Config(RobotConfig):
    """Configure a MechArm270 using its factory-calibrated joint angles."""

    port: str
    cameras: dict[str, CameraConfig] = field(default_factory=dict)
    baudrate: int = 115200
    speed: int = 5
    max_relative_target: float = 2.0
    calibration_verified: bool = False
    allow_experimental_motion: bool = False
    pump_enabled: bool = False
    # Absolute joint targets from a trained policy (rollout): clip targets to the
    # joint limits, limit each step relative to the *measured* joints, and treat the
    # pump as on above 0.5. Keyboard teleoperation and recording leave this off.
    policy_control: bool = False
    # Move to the home pose (all joints 0°) right after connecting, before a policy
    # starts. Used by inference; waits until the arm arrives or aborts the run.
    home_on_connect: bool = False
    # Policy control: minimum time between joint commands. Streaming a new target
    # every 30 fps tick makes firmware 1.3 drop serial replies while it re-plans,
    # stalling reads for 0.5 s. Measured on the arm during motion: 0.12 s -> 6/90
    # ticks stalled, 0.2 s -> 2/90, 0.3 s -> 0/90. The firmware interpolates between
    # targets, so motion stays smooth.
    policy_command_interval_s: float = 0.3
    policy_j1_deadband_deg: float = 0.0

    def __post_init__(self):
        super().__post_init__()
        if not 0 <= self.policy_j1_deadband_deg <= 1.5:
            raise ValueError("policy_j1_deadband_deg must be between 0 and 1.5 degrees")
        if not 1 <= self.speed <= 10:
            raise ValueError("speed must be between 1 and 10")
        if not 0 < self.max_relative_target <= 2:
            raise ValueError(
                "max_relative_target must be greater than 0 and at most 2 degrees"
            )
