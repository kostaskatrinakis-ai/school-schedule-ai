using System.Text.Json.Nodes;
using SchoolScheduleAI.Views.Pages;

var checks = 0;
void Check(bool value, string message) { if (!value) throw new Exception(message); checks++; }
var data = JsonNode.Parse("""
{"schedule_frame":{"periods_per_day":7},"teachers":[{"id":"t","max_weekly_hours":16}],
"external_schools":[{"id":"s","name":"Άλλο Γυμνάσιο","co_located":false,"travel_periods":1}],
"external_teaching":[{"id":"e","teacher_id":"t","school_id":"s","day":"Thursday","periods":[4,5],"all_day":false,"teaching_hours_known":true}],
"base_schedule":{"scheduled_assignments":[{"requirement_id":"a","entries":[
{"teacher_id":"t","slot":{"day":"Thursday","period":1}},
{"teacher_id":"other","co_teacher_id":"t","slot":{"day":"Thursday","period":2}},
{"teacher_id":"t","slot":{"day":"Thursday","period":2}}]}]}}
""")!.AsObject();
var original = data.ToJsonString();
var slots = ExternalSchoolDisplay.Slots(data, "t");
Check(slots["Thursday:4"].Kind == "external" && slots["Thursday:5"].Kind == "external", "External teaching must override reserved travel.");
Check(slots["Thursday:3"].Kind == "travel" && slots["Thursday:6"].Kind == "travel", "Reserve travel on both sides.");
Check(!slots.ContainsKey("Thursday:2"), "Travel reserve must not expand beyond the configured duration.");
var totals = ExternalSchoolDisplay.Totals(data, data["base_schedule"], "t");
Check(totals == (2, 2, true), "Co-teaching and simultaneous local entries count a teaching period once; external remains separate.");
Check(data.ToJsonString() == original, "Presentation must never mutate local teaching requirements or schedules.");
data["external_schools"]![0]!["co_located"] = true;
Check(ExternalSchoolDisplay.Slots(data, "t").Count == 2, "Co-located schools need no travel reserve.");
data["external_teaching"]![0]!["all_day"] = true;
data["external_teaching"]![0]!["teaching_hours_known"] = false;
data["external_teaching"]![0]!["periods"] = new JsonArray();
Check(ExternalSchoolDisplay.Slots(data, "t").Count == 7, "An unknown full day is still unavailable locally.");
Check(ExternalSchoolDisplay.Totals(data, data["base_schedule"], "t") == (2, 0, false), "Unknown full day must never invent seven teaching hours.");
data["external_teaching"]![0]!["teaching_hours_known"] = true;
data["external_teaching"]![0]!["periods"] = new JsonArray(1, 2);
Check(ExternalSchoolDisplay.Totals(data, data["base_schedule"], "t") == (2, 2, true), "Known full day counts only explicitly declared teaching periods.");
data["teacher_travel"] = JsonNode.Parse("""[{"id":"trip","teacher_id":"t","day":"Friday","periods":[2,3]}]""");
var withTravel = ExternalSchoolDisplay.Slots(data, "t");
Check(withTravel["Friday:2"].Manual && withTravel["Friday:3"].Kind == "travel", "Explicit travel has its own projection and editable source.");
Check(withTravel["Friday:2"].Label.Contains("Δηλωμένη"), "Manual travel differs from automatic reserve in explanation.");
Check(ExternalSchoolDisplay.Totals(data, data["base_schedule"], "t") == (2, 2, true), "Travel does not count toward local or total teaching.");
data["teacher_travel"]![0]!["teacher_id"] = "other";
Check(!ExternalSchoolDisplay.Slots(data, "t").ContainsKey("Friday:2"), "Travel belongs only to selected teacher.");
data["external_teaching"]![0]!["excluded_periods"] = new JsonArray(1);
Check(!ExternalSchoolDisplay.Slots(data,"t").ContainsKey("Thursday:1"), "Full-day exclusions release only the selected period.");
Check(ExternalSchoolDisplay.Totals(data,data["base_schedule"],"t").External == 1, "Excluded teaching periods do not count toward external load.");
data["external_teaching"]![0]!["all_day"] = false;
data["external_teaching"]![0]!["periods"] = new JsonArray(4);
data["external_teaching"]![0]!["excluded_periods"] = new JsonArray();
data["external_schools"]![0]!["co_located"] = false;
var stable = data.ToJsonString();
var draft = new ExternalAvailabilityDraft(data,"t",new Dictionary<string,string>());
draft.Set("Thursday:4","allowed");
Check(!draft.Slots().ContainsKey("Thursday:3") && !draft.Slots().ContainsKey("Thursday:5"), "Removing external lesson recalculates neighboring automatic travel in draft.");
Check(draft.Changes().Count == 1, "Only clicked cells are sent, never derived travel neighbors.");
Check(data.ToJsonString() == stable, "Draft clicks do not mutate persisted source model.");
draft.Set("Thursday:4","external");
Check(draft.Changes().Count == 0 && draft.Slots()["Thursday:3"].Kind == "travel", "Returning to original external state restores detailed source and transit without an override.");
draft.Set("Monday:2","external");
Check(draft.Slots()["Monday:2"].Label == "Μάθημα · Άλλο σχολείο", "Generic draft requires no invented school identity.");
draft.Set("Monday:2","travel");
Check(draft.Slots()["Monday:2"].Manual, "External to manual-travel draft replaces the selected cell.");
draft.Set("Monday:2","allowed");
Check(draft.Changes().Count == 0, "Full five-state cycle leaves no change to save.");
Console.WriteLine($"PASS: {checks} external-school presentation assertions.");
