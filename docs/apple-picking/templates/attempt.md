# Apple Picking attempt record

Copy one record per demonstration or policy attempt. Use unknown for an unobserved outcome rather than assuming success.

| Field | Value |
| --- | --- |
| Attempt ID, date, and local time | |
| Controller and Security Supervisor | |
| Mode | Demonstration teleoperation / demonstration hand guiding / autonomous policy |
| Task and agreed success definition | |
| Station and setup revision | |
| Software version or commit | |
| Dataset revision and episode ID | |
| Training job and checkpoint | |
| Camera mapping | |
| Scene photo or target and distractor coordinates | |
| Initial pose and reset condition | |
| Change since baseline | |
| Apple deposited | Yes / no / unknown |
| Pear or orange disturbed | Yes / no / unknown; describe |
| Human interventions and retries | |
| Cycle seconds and timing boundaries | |
| Outcome | Success / partial / failed / blocked |
| First failed phase | Perception / approach / seal / detach / carry / release / none / unknown |
| Observed error or failure | |
| Evidence path or video timestamps | |
| Next change and owner | |

## Phase notes

| Phase | Observation and timestamp |
| --- | --- |
| Perception | |
| Approach | |
| Seal | |
| Detach | |
| Carry | |
| Release | |

Pump commanded on or off is a control value. Record pressure or seal detection only when a real sensor supplies it.

Keep outcome denominators: successful picks / all attempts, distractor disturbances / all attempts, and assisted attempts / all attempts. Report cycle time with its start and stop definition and identify whether it covers successful attempts only.
