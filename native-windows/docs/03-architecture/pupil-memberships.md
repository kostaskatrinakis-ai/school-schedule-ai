# Teaching-group coverage in emergency schedules

The default path requires only declared base classes, parallel-group families and pupil counts. Base classes have distinct pupils. Different partitions of the same base class retain their existing synchronization, rotation and assignment rules.

When two families become partial after absences, `pupil_possible_paths.py` enumerates the Cartesian product of their declared alternatives (including any unassigned remainder). Each real pupil necessarily belongs to one alternative path. The emergency solver checks every path, retains conservative base-class collision constraints, and never invents a membership mapping. The generator, independent candidate validator and acceptance path use the same contract. More than 4,096 paths for one base class is rejected explicitly rather than silently dropping possibilities.

Possible-path counts are upper bounds, not an actual roster. Supervision is aggregated by base class, period and waiting/early-departure category. Disjoint marginal counts tighten upper bounds. The UI and Excel distinguish “έως … μαθητές”; optimization diagnostics explicitly concern possible paths. Exact pupil-gap optimality is not claimed for an unknown composition.

Optional `Section.member_student_numbers` maps base IDs to stable anonymous numbers in `1...count`. Complete declarations permit compression into exact cohorts and precise counts. No names are stored or required. Missing declarations retain conservative emergency generation. A full-class group is inferable from its count; unknown partial intersections are never assigned automatically.

The editor validates counts, ranges, duplicate numbers, base references and overlapping parallel groups. Saving is atomic per base class, checks the source revision and preserves the regular timetable. JSON/SQLite/Excel and both native projections preserve the field. Empty new fields are omitted from the source digest when the entire school has no explicit memberships, preserving compatibility with older plans.

`emergency_group_rules.py` excludes declared group-specific rules and relations from relaxation choices. Forged approvals are rejected by the same allowed-choice check. Parallel blocks and rotation synchronization remain structural hard constraints, with or without optional memberships. Actual absences, resource collisions and the seven-period limit stay hard.

Practical review uses a separate integer transportation model over aggregate marginal counts. It verifies every potential pupil itinerary and maximizes the number needing supervision over all feasible intersection tables, without calling production cohort helpers. The former 42 input rejections now run on the unchanged count-only school snapshot.
