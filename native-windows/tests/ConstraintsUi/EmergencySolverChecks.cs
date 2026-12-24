using System.Reflection;
using System.Text.Json.Nodes;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.LogicalTree;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Pages;

internal static class EmergencySolverChecks
{
    private static JsonObject Read(string value) => JsonNode.Parse(value)!.AsObject();
    private static IEnumerable<T> Items<T>(Control root) => root.GetLogicalDescendants().OfType<T>();

    internal static void Run(Action<bool, string> check)
    {
        // Keep the page detached. Its controls and requests do not require a profile or Python.
        var page = new EmergencyPage(null!);
        const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Instance;
        object? Call(string name, params object[] args) => typeof(EmergencyPage).GetMethod(name, flags)!.Invoke(page, args);
        var day = new EntityChoice("Monday", "Δευτέρα");
        JsonObject Request() => (JsonObject)Call("EmergencyRequest", day)!;
        var controls = (Control)Call("EmergencySolverControls")!;
        ToggleButton Option(string id) => Items<ToggleButton>(controls).Single(button => Equals(button.Tag, id));
        var fetInfo = Items<TextBlock>(controls).Single(t => t.Text?.Contains("fet-cl") == true);
        var initial = Request();
        check(!initial.ContainsKey("solver_engine") && Option("ortools").IsChecked == true && !fetInfo.IsVisible,
            "Keep the original OR-Tools request and selection until the engine changes.");
        check(initial["solver_workers"]!.GetValue<int>() == 2 && initial["time_budget_seconds"]!.GetValue<double>() == 180,
            "Preserve the existing time and worker defaults.");
        Option("4").IsChecked = true;
        Option("fet").IsChecked = true;
        var fet = Request();
        check(fet["solver_engine"]?.ToString() == "fet" && !fet.ContainsKey("fet_executable")
            && fet["solver_workers"]!.GetValue<int>() == 1, "FET must use the configured local installation.");
        check(Option("4").GetLogicalAncestors().OfType<StackPanel>().Any(p => !p.IsVisible)
            && fetInfo.IsVisible && Option("ortools").IsChecked == false, "Show the FET hint and hide CP-SAT settings.");
        Option("ortools").IsChecked = true;
        check(Request()["solver_engine"]?.ToString() == "ortools" && Request()["solver_workers"]!.GetValue<int>() == 4
            && !fetInfo.IsVisible, "Restore the chosen OR-Tools worker count after FET.");

        var candidate = Read("""
            {"emergency_plan":{"id":"E","format_version":4,"day":"Monday","target_date":"2026-12-14",
            "absent_teacher_periods":{"T":[2,3]},"absent_section_ids":["Γ1"],"unavailable_room_ids":["H"],
            "solver_execution":{"engine":"FET","cp_sat_calls":0},"solver_status":"FEASIBLE",
            "validation":{"duty_changes":[{"message":"Εφημερία στο προαύλιο"}]},"diagnostics":["Εφημερία στο προαύλιο"]}}
            """);
        typeof(EmergencyPage).GetField("_candidate", flags)!.SetValue(page, candidate);
        Call("SyncCandidateInputs", (object)new[] { day });
        var restored = Request();
        check(restored["solver_engine"]?.ToString() == "fet" && restored["target_date"]?.ToString() == "2026-12-14"
            && restored["absent_teacher_periods"]?["T"]?.ToJsonString() == "[2,3]"
            && restored["absent_section_ids"]?[0]?.ToString() == "Γ1" && restored["unavailable_room_ids"]?[0]?.ToString() == "H",
            "Reopening a candidate should restore its solver, absences, room and date.");
        Call("RenderPending");
        var pending = (ContentControl)typeof(EmergencyPage).GetField("_pending", flags)!.GetValue(page)!;
        var labels = Items<TextBlock>(pending).Select(t => t.Text ?? "").ToArray();
        check(labels.Any(t => t.Contains("FET") && t.Contains("FEASIBLE")) && !labels.Any(t => t.Contains("CP-SAT")),
            "Identify FET and feasibility in the result without claiming optimality.");
        check(labels.Count(t => t == "Εφημερία στο προαύλιο") == 1, "Show the reassigned duty exactly once.");
        bool HasButton(string caption) => Items<Button>(pending).Any(button => Equals(button.Content, caption));
        check(!HasButton("Νέα αναζήτηση") && HasButton("Αποθήκευση") && HasButton("Εξαγωγή αυτής της πρότασης σε Excel"),
            "FET supports acceptance and export, without refining a FET candidate.");
        var plan = candidate["emergency_plan"]!.AsObject();
        plan["solver_execution"] = Read("""{"engine":"CP-SAT","cp_sat_calls":2}""");
        plan["solver_workers"] = 8;
        Call("RestoreEmergencySolver", plan);
        Call("RenderPending");
        check(HasButton("Νέα αναζήτηση") && !Request().ContainsKey("solver_engine") && Request()["solver_workers"]!.GetValue<int>() == 8,
            "Keep refinement available on OR-Tools candidates and restore saved settings.");
        var retry = (Control)Call("RelaxationReview", new JsonObject())!;
        check(Items<Button>(retry).Any(b => b.Content?.ToString()?.Contains("Google OR-Tools") == true),
            "Explicitly identify the solver used for a retry with relaxations.");
        Groups(check);
    }

    private static void Groups(Action<bool, string> check)
    {
        var school = Read("""
            {"school_type":"gel","teachers":[{"id":"T","name":"Παύλου"}],"subjects":[{"id":"S","name":"Φυσική"}],
             "sections":[{"id":"Γ1","name":"Γ1"},{"id":"Γ2","name":"Γ2"},{"id":"Γ3","name":"Γ3"},
             {"id":"GEL_G","name":"Θετικές","is_teaching_group":true,
              "member_section_ids":["Γ1","Γ2","Γ3"],"member_student_counts":{"Γ1":2,"Γ2":3,"Γ3":0}}],
             "teaching_requirements":[{"id":"R","teacher_id":"T","section_id":"GEL_G","subject_id":"S"}]}
            """);
        var plan = Read("""
            {"day":"Monday","absent_section_ids":["Γ1"],"repaired_schedule":{"scheduled_assignments":[
              {"requirement_id":"R","entries":[{"slot":{"day":"Monday","period":2}}]}]}}
            """);
        foreach (var compact in new[] { true, false })
        {
            var teacher = EmergencyScheduleProjection.Rows(school, plan, "teacher", compact).Single();
            var section = EmergencyScheduleProjection.Rows(school, plan, "section", compact).Single();
            check(teacher.Cells[2].Contains("Θετικές (Γ2)") && !teacher.Cells[2].Contains("Γ1") && !teacher.Cells[2].Contains("Γ3"),
                "Group labels must exclude absent sections and zero participation.");
            check(section.Id == "Γ2" && section.Cells[2].Contains("Θετικές"), "Keep the group name on the participating section.");
        }
        school["school_type"] = "gymnasium";
        check(EmergencyScheduleProjection.Rows(school, plan, "teacher", true).Single().Cells[2] == "Γ2 + Γ3",
            "Leave the original mixed section display intact for Gymnasium.");
    }
}
