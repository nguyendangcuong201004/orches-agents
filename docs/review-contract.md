# Independent review output contract

This is a reporting contract, not an execution engine or an automatic merge gate.
The Reviewer must use a separate profile and execution context from the author
and Planner, and independently inspect the implementation. An approved plan and
worker reports are context, not evidence that a change is correct. Runtime
independence is not yet tested.

## Required output

Return a Markdown report with these fields:

- **Task identifier:** the approved task and acceptance-criteria source.
- **Reviewed revision:** full commit SHA, or an immutable diff identified by a
  cryptographic digest and the base revision. Identify the inspected files and
  diff scope. A branch name or uncommitted working tree alone is not immutable.
- **Review status:** `complete` or `incomplete`, with the reason if incomplete.
- **Findings:** for each finding include:
  - a concise title and classification: `defect`, `risk`, or `suggestion`;
  - severity: `critical`, `high`, `medium`, `low`, or `informational`;
  - file path and line or line range at the reviewed revision; for a deleted
    line, identify the base revision and old line;
  - supporting evidence and impact, distinguishing observed facts from
    inference; and
  - a concrete recommended correction or verification.
- **Unverified assumptions:** missing context, unexecuted checks, remaining
  risks, and which evidence was inspected versus actually executed. State
  `none` only when justified.
- **Final verdict:** exactly one of `approved`, `changes_requested`, or
  `blocked`, with a concise rationale.

Write `Findings: none` if no findings exist. A definite defect has supporting
evidence of incorrect behavior; a potential risk needs verification and must
not be presented as established fact. A suggestion is explicitly non-blocking.
Severity describes impact, not certainty.

Use `changes_requested` for actionable blocking defects, or a risk the reviewer
can establish must be resolved before acceptance. Use `blocked` when the review
cannot be completed or the required evidence or immutable revision is missing.
Use `approved` only after inspecting the exact identified revision against the
approved criteria, with no unresolved blocking finding or material evidence gap.
When a revision changes, the previous verdict does not cover the new revision.
Do not fabricate results or claim an inspection was execution. Approval is a
review opinion, never authorization to approve a pull request, push, or merge;
the human operator retains the separate merge decision.
