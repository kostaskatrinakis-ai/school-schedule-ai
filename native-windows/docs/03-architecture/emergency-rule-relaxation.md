# Emergency rule exceptions

Updated 2026-10-13. The implementation is shared by the macOS and Windows Python runtimes. No school-specific names or identifiers influence the policy.

## Boundaries

- `services/emergency_relaxation.py` builds the current school's exception catalogue, binds acknowledgement to the school snapshot and absence request, creates an effective copy, and reports actual deviations against the original rules.
- `services/emergency_workflow.py` returns a proposal only after proven `INFEASIBLE`. It does not run a relaxed solve before acknowledgement. `UNKNOWN` and invalid input remain distinct.
- `solvers/emergency_relaxation_objective.py` prioritizes weighted approved-rule deviations, selected room-calendar exceptions and general-policy exceptions before pupil gaps, departure times and movement.
- `EmergencyPlan.relaxation_approval` persists the acknowledgement in format version 5. Acceptance, refinement and export reconstruct the effective rules and recompute validation. They never trust a client's validation messages as proof.
- macOS uses `EmergencyRelaxationSheet` and `AppStateEmergencyRelaxation`; Windows uses `EmergencyPage.Relaxation.cs`. Native requests use the proposal's immutable retry payload.

## Invariants

Actual emergency full-day/hourly absences, absent pupils, explicitly closed rooms, teacher/pupil/room collisions, lesson identities, room compatibility/capacity, fixed other weekdays and the seven-period maximum cannot be approved away. Standing availability may be selected only when the user confirms that the resource really is available. Core pupil membership checks are never exceptions.

Relaxing a teacher day-off policy must not invent daily-presence requirements on new weekdays. Daily-presence eligibility uses the original availability calendar. Original school data are never mutated; exceptions are part of one emergency plan.

The exception catalogue contains eligible current rules, not a claimed minimal unsatisfiable core. A selection can still be infeasible. Hard-only teacher/section/day rules are disabled in the effective copy when explicitly approved because they have no soft representation; fixed day assignments do not change. Other registered hard rules become preferences. The solver's deviation objective is weighted, not a minimum count of distinct violated rules.

## Input uncertainty

Partial coverage in multiple pupil partitions needs their intersections. Counts per base class alone cannot establish individual attendance, gaps or departure times. The current data model does not store those intersections. Such requests remain `INVALID_INPUT` before CP-SAT, even when scheduling rules are relaxed. A general future extension must validate consistent anonymous pupil memberships or a complete partition-intersection representation; it must not infer membership from names or similar counts.

## Native UI

The macOS flow uses native SwiftUI checkboxes and sheet actions, inheriting the app's appearance/accessibility settings. See Apple's [Sheets guidance](https://developer.apple.com/design/human-interface-guidelines/sheets), [Alerts guidance](https://developer.apple.com/design/human-interface-guidelines/alerts) and [Materials guidance](https://developer.apple.com/design/human-interface-guidelines/materials). The Windows flow presents the same choices and acknowledgement action in the emergency result panel.
