# Team plan

Task and judging criteria: fill in after the opening briefing.

| Responsibility | Owner | First deliverable |
|---|---|---|
| Robot operation and demonstrations | TBD | Repeatable teleoperation and one recorded episode |
| Dataset and GPU training | TBD | One inspected export and a short training run |
| Controller integration | TBD | One repeatable, limited behaviour |
| Demo, measurements and notes | TBD | Run log and a short video showing actual results |

People can combine roles. One person owns arm operation at a time.
Agree on reset conditions, camera placement, dataset naming and motor order.

## Opening decisions

- What behaviour counts as a successful attempt?
- What human assistance is allowed, and how will we report it?
- Which small subtask can we demonstrate first?
- Will the baseline use the event-tested IK/controller interface, imitation
  learning, or both with separate responsibilities?
- Which conditions will we keep fixed while improving the first version?

## Working rhythm

Make one change at a time. Save the configuration and checkpoint for each run.
Log every attempt, including failures and human interventions. Keep a working
baseline available while improving a second version. Leave time to record a
demo and explain the remaining limits.
