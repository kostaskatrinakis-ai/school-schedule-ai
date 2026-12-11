using System.Text.Json.Nodes;
using SchoolScheduleAI.ViewModels.Pages;
static class ScenarioAudit
{
    public static void Run(string root)
    {
        var school=JsonNode.Parse(File.ReadAllText(Path.Combine(root,"school.json")))!.AsObject();
        var summary=JsonNode.Parse(File.ReadAllText(Path.Combine(root,"summary.json")))!.AsArray();
        var errors=new List<string>(); var checkedCount=0;
        foreach(var item in summary.Where(x=>x?["status"]?.ToString()=="ok"))
        {
            var id=item!["id"]!.ToString();
            var plan=JsonNode.Parse(File.ReadAllText(Path.Combine(root,id+".json")))!["emergency_plan"]!.AsObject();
            var original=plan.ToJsonString();
            var teachers=EmergencyScheduleProjection.Rows(school,plan,"teacher",false).ToDictionary(x=>x.Id);
            var sections=EmergencyScheduleProjection.Rows(school,plan,"section",false).ToDictionary(x=>x.Id);
            foreach(var t in plan["absent_teacher_ids"]!.AsArray()) if(teachers.ContainsKey(t!.ToString()))errors.Add(id+": absent teacher shown");
            if(plan["absent_teacher_periods"] is JsonObject partial)
                foreach(var absence in partial)
                    foreach(var period in absence.Value!.AsArray())
                        if(teachers.TryGetValue(absence.Key,out var absentRow)&&absentRow.Cells.ContainsKey(period!.GetValue<int>()))
                            errors.Add(id+": teacher shown during hourly absence");
            foreach(var s in plan["absent_section_ids"]!.AsArray()) if(sections.ContainsKey(s!.ToString()))errors.Add(id+": absent section shown");
            foreach(var e in ScheduleData.Lessons(plan["repaired_schedule"]))
            {
                var section=ScheduleData.Objects(school["sections"]).Single(s=>ScheduleData.S(s,"id")==e.SectionId);
                var ids=section["member_section_ids"] is JsonArray { Count: > 0 } members ? members.Select(x=>x!.ToString()).ToArray() : new[]{e.SectionId};
                var absentSections=plan["absent_section_ids"]!.AsArray().Select(x=>x!.ToString()).ToHashSet();
                foreach(var sid in ids.Where(s=>!absentSections.Contains(s)))
                    if(!sections.TryGetValue(sid,out var sectionRow)||!sectionRow.Cells[e.Period].Contains(ScheduleData.Name(school,"teachers",e.TeacherId)))errors.Add(id+": wrong teacher in section cell");
                if(!teachers.TryGetValue(e.TeacherId,out var row)||!row.Cells.ContainsKey(e.Period))errors.Add(id+": actual teacher missing");
                if(e.CoTeacherId.Length>0&&(!teachers.TryGetValue(e.CoTeacherId,out var co)||!co.Cells.ContainsKey(e.Period)))errors.Add(id+": support teacher missing");
            }
            if(plan.ToJsonString()!=original)errors.Add(id+": projection mutated plan");
            checkedCount++;
        }
        File.WriteAllText(Path.Combine(root,"native-projection.json"),System.Text.Json.JsonSerializer.Serialize(new{ @checked=checkedCount, errors}));
        if(errors.Count>0)throw new Exception(string.Join("\n",errors));
        Console.WriteLine($"PASS: {checkedCount} scenario projections; no absent or missing actual teachers or sections.");
    }
}
