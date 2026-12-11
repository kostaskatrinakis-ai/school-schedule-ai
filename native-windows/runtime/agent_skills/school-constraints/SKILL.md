---
name: school-constraints
description: Map teacher availability and teaching restrictions to constraints the timetable solver actually supports.
---

# School constraints

Inspect existing constraints, assignments and the active schedule frame first. Reuse matching constraints. All hours here are numbered teaching periods, not clock times.

* “Να σχολάει στο 5ωρο” means `teacher_max_period` with max_period 5; it does not mean five teaching hours per day.
* “Όχι 1η ώρα” means `teacher_avoid_first_period` for the whole week. If a day is specified, use `unavailable` for period 1 on that day. Likewise, a last-period limit on specific days uses `unavailable` for the later periods on those days; the legacy `teacher_max_period` applies to the whole week.
* “Όχι Δευτέρα 6η και 7η” means teacher `unavailable` on Monday with periods [6,7]. With no period, an explicitly excluded day means `teacher_day_off`.
* “Μόνο Τρίτη και Πέμπτη στο σχολείο μας” means exclude the other active school days. A note naming another school is not proof of availability here.
* “3 μέρες την εβδομάδα” specifies a count, not which days. Ask which days; never choose days yourself. “Πέμπτη 5-6-7” without an availability/exclusion cue needs that distinction first.
* Consecutive teaching uses `teacher_consecutive_subject` with teacher_id, subject_id, and section_id. Inspect the assignment: the supported solver constraint groups the subject's hours within a day. Set min_consecutive_periods=2 for an explicit double period (or the specified length). This ensures at least one block of that length in the week. An active hard explicit block permits same-day repetitions only for its actual assignment and declared day scope, up to the requested block length or the normal daily cap. Soft, disabled and unquantified consecutive rules do not create this exception. A separately saved hard subject_spread rule remains independent and can conflict.

Use only supported scope/type combinations from the current schema. Shared-room reservations, teacher attendance, and pupil lesson sequences have different targets. For locked slots use the candidate refinement tool with actual entries from the saved schedule. Never infer a student's disability or store the personal reason for a scheduling rule.

* “Μετά από 4 συνεχόμενες ώρες να έχει κενό με βάρος 10” uses teacher scope,
  `teacher_break_after_consecutive`, `min_consecutive_periods:4`, `weight:10`,
  `is_hard:false`. Create or update one rule for each named teacher. This counts
  ALL subjects/classes and co-teaching, independently of assignment hours. The
  immediately following teaching period must be free; a run ending at the end
  of the school day needs no extra period. An optional day scopes this rule.
  Explicit mandatory wording sets `is_hard:true`. Never translate it into
  teacher_desired_gaps or teacher_consecutive_subject, which mean other things.
* Preserve every requested action in a message containing constraints AND
  assignment corrections. Batch them in one `apply-intent` transaction.

## Editable rules shared with native UI

Always inspect actual IDs with `inspect-school`, read current rules and reuse an
existing rule. Use `preview-intent` before an uncertain compound change. The
following payloads are supported by `apply-intent` and the native editor:

- Room calendar: use `set-availability-grid` with `scope:room`, the actual
  `target_id`, and all active day/period cells set to `allowed` or `blocked`.
  This stores the canonical `Room.unavailable_slots`; do not also create duplicate
  room-unavailable constraints. Room reservations are hard. `is_enabled:false`
  preserves the grid while disabling enforcement. Unknown capacity is null,
  never invented or replaced with zero. A known supported subject is not proof
  that all its assignments must use the room.
- Mandatory subject room: `update_subject` with `subject:{id,required_room_id}`.
  It applies to existing and future assignments. Null removes that binding.
  `assignment.room_id` is a hard assignment-specific room. Conflicting subject
  and assignment rooms are errors, not silently overwritten choices.
- Soft avoidance of Friday seventh period: `create_constraint`, scope `teacher`,
  type `unavailable`, `teacher_id`, `day:Friday`, `periods:[7]`,
  `is_hard:false`, and an explicit weight. "Αν γίνεται" means a preference.
- Leave by fifth every teaching day: type `teacher_max_period`, `max_period:5`,
  `min_days:null`. For at least one teaching day, set `min_days:1`. These use the
  last occupied period, not a daily load cap. Blank days do not satisfy min_days.
  Optional `day` scopes the rule. Preserve the requested hard/soft choice.
- Start first period whenever teaching: scope `teacher`,
  type `teacher_start_period`, `period:1`. This permits later lessons. "Only
  first period" instead means availability restricted to first period and may
  be impossible; clarify before equating these statements.
- School leadership: `update_school_config` with `director_teacher_id` and
  `deputy_teacher_id`. They must be different existing teachers. Nonoverlap is
  scope `global`, type `staff_no_overlap`, `use_school_leadership:true`.
  Alternatively set false and `teacher_ids:[id1,id2]`. All co-teaching counts.
- One shared school day finishing by sixth: scope `global`, type
  `school_early_finish`, `max_period:6`, `min_days:1`, `min_daily_periods:6`.
  Leave `day:null` for solver choice or specify a real day. All classes, groups,
  rotations and co-teachers share the same early day. Do not satisfy this with
  different early days per class or shorten pupil days below the stated minimum.
- Different occurrences adjacent to different subjects: scope `global`, type
  `lesson_adjacency`, `anchor_requirement_id`, and
  `adjacency_links:[{requirement_id,order},...]`. Every link uses a distinct
  weekly occurrence of the anchor. `order:either` permits either order;
  `before` means anchor immediately before its target; `after` means immediately
  after. Same day and no intervening period are required. Use actual teaching
  group requirement IDs, not fabricated base-section assignments. Existing
  parallel/rotation synchronization still applies to the whole paired slot.

All constraints accept `is_enabled`, `is_hard`, and weight 1–100. To modify an
existing rule use `update_constraint` with its exact `id` and only changed fields;
unspecified fields and ID survive. Explicit null clears optional day/min_days.
To delete use `delete_constraint` with exact ID, following the app's destructive
confirmation policy. Inspect persisted data after save and only then claim
success. Do not generate or replace a saved timetable just because rules changed.
Explain that its placements need revalidation/regeneration. Ask about ambiguous
names, contradictory rooms or missing sequence order; never invent a classroom
floor, capacity, medical or family information. Use neutral scheduling semantics.

## Gap preferences and compound relations

Daily `teacher_max_gaps` with `desired_gaps` and weekly `max_gaps_per_week`
with `max_weekly_gaps` coexist. Zero is valid. Teacher preferences normally
use `is_hard:false` and a weight. `set-teacher-gap-rule` also accepts
`rule:max_weekly_gaps,value:N`; never replace an unrelated daily cap.
General gap fairness is `update_solver_rules` with `optimize_gap_fairness`
and `gap_fairness_weight` (1–100). It minimizes the difference between highest
and lowest weekly interior gap totals of participating teachers.

For a shared daily cap of Math and Physics, use global
`subject_set_daily_limit`, `subject_ids`, `section_ids`, and `max_count`.
Each selected class is checked separately; selected lesson periods count once,
including simultaneous declared groups. An empty `time_slots` covers the whole
week. To count selected periods only, use `time_slots:[{day,period},...]`.
For at most two days with teaching in selected late periods, use global
`teacher_time_region_days`, `teacher_ids`, explicit `time_slots`, and
`max_days:2`. Each teacher is checked separately; co-teachers count as present.
These types accept `is_hard`, weight, and `is_enabled`. Names resolve through
the same action executor; inspect IDs and preview compound changes first.
Weekly emergency repair includes fixed other days and actual surviving
co-teachers. Never infer which hard constraints the user permits relaxing.

## Weekly subject distribution (policy version 1)

The existing `enforce_different_days_for_short_subjects` stored flag now controls
all subjects, not only short ones; preserve an explicit false and never change
it merely to make a timetable feasible. The default is hard. Aggregate actual
requirements for the same subject along each declared class/pupil-group path;
co-teaching counts once and legacy shadow assignments do not count. Four hours
need four days. Above the active day count, use every day with daily cap
ceil(weekly hours / active school days). Availability does not shrink that
school-week denominator. Report a named conflict when hours, hard availability,
locks or other rules cannot meet it. Explicit `subject_spread` rules use the same
aggregate targets with their saved hard/preference flag and weight; their
minimum-day and excess-period deviations are audited independently. Missing
cross-family pupil membership is not guessed. Do not move a saved timetable
when changing or auditing a rule.
