using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;
if (args.Length == 2 && args[0] == "--audit") { foreach (var path in args[1].Split('\n',StringSplitOptions.RemoveEmptyEntries)) ScenarioAudit.Run(path); return; }
var school = JsonNode.Parse("""
{"teachers":[{"id":"PRIMARY","name":"Γαρδενάκη"},{"id":"COVER","name":"Συνδιδάσκων"}],"subjects":[{"id":"S","name":"Μάθημα"}],"sections":[{"id":"A","name":"Α1"}],"teaching_requirements":[{"id":"Q","teacher_id":"PRIMARY","co_teacher_id":"COVER","subject_id":"S","section_id":"A"}]}
""")!.AsObject();
var plan = JsonNode.Parse("""
{"day":"Monday","format_version":2,"absent_teacher_ids":["PRIMARY"],"repaired_schedule":{"scheduled_assignments":[{"requirement_id":"Q","entries":[{"teacher_id":"COVER","co_teacher_id":null,"slot":{"day":"Monday","period":1}}]}]}}
""")!.AsObject();
var original = plan.ToJsonString();
var sections = EmergencyScheduleProjection.Rows(school, plan, "section", false);
if (!sections.Single().Cells[1].Contains("Συνδιδάσκων") || sections.Single().Cells[1].Contains("Γαρδενάκη")) throw new Exception("Wrong teacher in section grid");
var teachers = EmergencyScheduleProjection.Rows(school, plan, "teacher", false);
if (teachers.Count != 1 || teachers[0].Id != "COVER") throw new Exception("Wrong teacher grid");
if (plan.ToJsonString() != original) throw new Exception("Projection mutated plan");
Console.WriteLine("PASS: actual replacement in both grids; absent primary omitted; source unchanged.");
var pupilSchool = JsonNode.Parse("""
{"teachers":[{"id":"T1","name":"Teacher 1"},{"id":"T2","name":"Teacher 2"}],"subjects":[{"id":"S","name":"Subject"}],"sections":[{"id":"B","name":"Class","count":4},{"id":"G1","name":"Group 1","is_teaching_group":true,"member_section_ids":["B"],"member_student_counts":{"B":2},"member_student_numbers":{"B":[1,2]}},{"id":"G2","name":"Group 2","is_teaching_group":true,"member_section_ids":["B"],"member_student_counts":{"B":2},"member_student_numbers":{"B":[3,4]}}],"teaching_requirements":[{"id":"Q1","teacher_id":"T1","subject_id":"S","section_id":"G1"},{"id":"Q2","teacher_id":"T2","subject_id":"S","section_id":"G2"}]}
""")!.AsObject();
var pupilPlan = JsonNode.Parse("""
{"day":"Monday","format_version":4,"repaired_schedule":{"scheduled_assignments":[{"requirement_id":"Q1","entries":[{"teacher_id":"T1","slot":{"day":"Monday","period":1}}]},{"requirement_id":"Q2","entries":[{"teacher_id":"T2","slot":{"day":"Monday","period":1}}]}]}}
""")!.AsObject();
var pupilCell = EmergencyScheduleProjection.Rows(pupilSchool,pupilPlan,"section",true).Single().Cells[1];
if (!pupilCell.Contains("[1–2]") || !pupilCell.Contains("[3–4]")) throw new Exception("Distinct pupil groups disappeared from compact grid");
Console.WriteLine("PASS: distinct memberships stay visible in the same compact class/period cell.");
