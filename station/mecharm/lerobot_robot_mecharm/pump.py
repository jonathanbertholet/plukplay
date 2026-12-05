"""Shared output sequence for the M5 suction pump and its exhaust valve.

Elephant Robotics' vertical-pump sequence switches output 5 high, pulses output
2 low for one second, then returns output 2 high. Leaving output 2 low keeps
the exhaust energized. Both outputs must finish high after an off command.
https://docs.elephantrobotics.com/docs/mycobot_280_m5_en/4-SupportAndService/Accessories/pump.html
"""

import threading
import time

_write_lock = threading.Lock()
_state_lock = threading.Lock()
_states: dict[str, dict] = {}


def pump_state(port: str) -> dict:
    with _state_lock:
        return dict(_states.get(port, {
            "commanded_on": None, "commanded_at": None, "source": None,
            "measured_on": None, "error": None,
        }))


def command_pump(controller, enabled: bool, *, port: str, source: str = "robot_session") -> dict:
    state = {
        "commanded_on": None, "commanded_at": None, "source": source,
        "measured_on": None, "error": None,
    }
    with _write_lock:
        try:
            if enabled:
                controller.set_basic_output(2, 1)
                time.sleep(0.05)
                controller.set_basic_output(5, 0)
                time.sleep(0.05)
            else:
                # Disable the motor before opening the exhaust. Always attempt
                # to leave both active-low outputs de-energized, even on error.
                try:
                    controller.set_basic_output(5, 1)
                    time.sleep(0.05)
                    controller.set_basic_output(2, 0)
                    time.sleep(1.0)
                finally:
                    try:
                        controller.set_basic_output(5, 1)
                    finally:
                        controller.set_basic_output(2, 1)
                        time.sleep(0.05)
            state["commanded_on"] = enabled
        except Exception as error:
            state["error"] = str(error)
            raise
        finally:
            state["commanded_at"] = time.time()
            with _state_lock:
                _states[port] = state
    return dict(state)
