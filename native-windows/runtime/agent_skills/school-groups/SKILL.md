---
name: school-groups
description: Create synchronized pupil groups, Gymnasium subject rotations and fixed foreign-language groups using actual school records.
---

# Pupil groups and simultaneous lessons

Use `inspect-school` to read sections, subjects, assignments, teachers and constraints. Identify the actual grade and school type from records. Apply this workflow to any school; examples are not records to insert. Ask ONE missing fact at a time and reuse answers already given.

Distinguish three operations: an ordinary whole class; two physical groups that rotate between subjects; fixed language groups drawn from one or more base classes. Only create split groups when the user requests a split. Never double the hours of an unsplit class. Existing IDs, memberships, teacher availability and capacity remain authoritative.

## Gymnasium rotation

`build-teaching-groups` with `preset:"stem"` creates two physical groups, both linked to the same base class and the same parallel group. The builder reads grade from the base class:

- Grade 1: EACH group has Informatics 2, Technology 1, Home Economics 1. Pupil time is 4 periods per group. Teacher load across both groups is 4 + 2 + 2, not the unsplit 2 + 1 + 1.
- Grades 2 and 3: EACH group has Informatics 1 and Technology 1. Pupil time is 2 periods; teacher load across both groups is 2 + 2. Do not add Home Economics.
- Every occupied slot has Informatics in one group and one complementary subject in the other. For grade 1 the four slot types are Info/Tech, Tech/Info, Info/Home, Home/Info. Their order and days are solver choices.
- Default `separate_primary_hours:true` prevents adjacent Informatics periods for each group, matching the requested app workflow. It is a scheduling preference, not a quotation of education law. Never impose an Informatics double period from an example. If the user requests consecutive periods, first reconcile this preference with their consecutive-lesson constraint.
- Sharing the Informatics teacher across both groups is expected: that teacher alternates groups. It does not waive simultaneous teaching or teacher conflicts. A teacher cannot teach both groups at the same time.

Tool example SHAPE (replace all IDs and counts from the user's school):
`{"preset":"stem","member_section_ids":["A1"],"group_a_count":13,"group_b_count":13,"group_a_member_counts":{"A1":13},"group_b_member_counts":{"A1":13},"separate_primary_hours":true,"replace_conflicts":false,"preview_only":true}`.
`group_a_count`/`group_b_count` mean physical groups; legacy `technology_count`/`it_count` aliases do not mean subject-only groups. Use the built-in preset only for the Gymnasium curriculum it describes. For other curricula use explicit section rotation metadata and user-supplied subject hours; never infer those hours from the school name.

Preview the rows, then use the same command with `preview_only:false` for an authorized creation. Inspect its returned IDs before creating dependent assignments with `apply-intent`. Existing unambiguous whole-class STEM assignments are moved into both groups once by the app; inspect the receipt and fresh assignments before adding anything. Never multiply them again or raise a teacher's maximum hours to hide an overload. Replacing assigned groups can be rejected; keep their IDs and resolve the conflict rather than delete/recreate them.

## Fixed language groups

For French/German use `preset:"language"`. Example structure:
`{"preset":"language","member_section_ids":["B1","B2"],"french_count":24,"german_count":26,"french_member_counts":{"B1":12,"B2":12},"german_member_counts":{"B1":13,"B2":13},"replace_conflicts":false,"preview_only":true}`.
The two groups share a parallel ID, attend at exactly the same times, and retain their chosen language. They never swap languages. Names are `B1+B2 (Γαλλικά)` and `B1+B2 (Γερμανικά)` using the base-class display names (never opaque storage IDs); both lessons appear under both base classes in the timetable.

Collect the number of pupils from EACH base class in each language. The two counts for a base class must add up to its stored size; each group's member counts must add up to its total. Do not invent which pupils chose a language. If the user explicitly says half and the stored size is even, calculate that half; for an odd size ask how to divide it. Other languages use `preset:"custom"` with actual subject IDs, custom counts and member counts. Read weekly language hours from the selected curriculum or ask; do not apply a universal rule to every school.

Before applying, inspect existing groups and ordinary language assignments. Do not add duplicates or treat an entire base class as belonging to both languages. If earlier whole-class language assignments exist, prepare an explicit update plan that moves them to the returned group IDs, with the correct single weekly allocation. Reconcile differing teachers or hours with one question before writing. Creating groups alone does not create teachers or lesson assignments.

## Support and verification

Co-teaching is simultaneous teaching by multiple teachers of one pupil group; it is not the same as a language split. For partial co-teaching the app can represent separate ordinary and co-taught requirements whose pupil hours sum to the original allocation. Do not add the supported hours on top of the original full allocation. A Τμήμα Ένταξης, parallel support and generic co-teaching are distinct; do not create a fake whole class to represent pull-out support. The current solver does not model individual pupil cohorts, arbitrary pull-out overlap or multiple support teachers on one requirement. Explain that boundary for such requests and ask for the school's approved allocation rather than infer it from diagnoses.

After writes inspect saved groups, memberships and assignments. Run the available validation. Generate a timetable only when asked, then check actual paired slots, teacher/room collisions, pupil hours and teacher load. Report unresolved missing assignments or infeasibility honestly. A preview or a model reply is not a persistence receipt. Preserve earlier successful changes when asking the next single clarification.
