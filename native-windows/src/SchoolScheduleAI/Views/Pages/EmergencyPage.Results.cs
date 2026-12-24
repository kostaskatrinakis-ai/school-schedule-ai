using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.ViewModels.Pages;
using SchoolScheduleAI.Views.Controls;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Views.Pages;

public sealed partial class EmergencyPage
{
    private void RenderPending()
    {
        if (_candidate?["emergency_plan"] is not JsonObject plan) { _pending.Content = null; return; }
        var save = Action(_candidate["original_plan"] is null ? "Αποθήκευση" : "Αποθήκευση αλλαγών", Accept); save.Classes.Add("primary");
        var body = new StackPanel { Spacing = 14, Children = { PlanSummary(plan), PlanGrid(plan),
            Action("Εξαγωγή αυτής της πρότασης σε Excel",()=>Export(plan)),NativeLayout.Row(save,Action("Απόρριψη",Discard)) } };
        if (UsesFet(plan))
            body.Children.Add(Ui.Secondary("Για νέα πρόταση με FET χρησιμοποίησε ξανά τη φόρμα δημιουργίας. Τα σχόλια αναζήτησης είναι διαθέσιμα μόνο σε προτάσεις Google OR-Tools."));
        else
        {
            var feedback = new TextBox { Watermark = "Σημείωση για τη νέα αναζήτηση, με τους ίδιους κανόνες", MinWidth = 280 };
            body.Children.Add(Ui.Secondary("Νέα αναζήτηση με Google OR-Tools"));
            body.Children.Add(NativeLayout.Row(feedback, Action("Νέα αναζήτηση", async () =>
            {
                if (string.IsNullOrWhiteSpace(feedback.Text)) return;
                await Retain(await Command("refine-emergency-schedule-candidate", new() { ["emergency_plan"] = plan.DeepClone(), ["feedback"] = feedback.Text }));
            })));
        }
        _pending.Content = Card("Πρόταση Έκτακτου (μη αποθηκευμένη)", body);
    }
    private void RenderSaved()
    {
        var plans = ScheduleData.Objects(School["emergency_plans"]).ToArray();
        if (plans.Length == 0) { _saved.Content = Card("Αποθηκευμένα Έκτακτα Προγράμματα", NativeLayout.Empty("Δεν υπάρχουν αποθηκευμένα έκτακτα προγράμματα", "", "emergency")); return; }
        var choices = plans.Select((p,i)=>new EntityChoice(ScheduleData.S(p,"id"),$"Έκτακτο {i+1} · {ScheduleData.DayLabel(ScheduleData.S(p,"day"))} · {Names(p,"absent_teacher_ids","teachers")} · Τμήματα: {Names(p,"absent_section_ids","sections")}")).ToArray();
        var picker = new ComboBox { ItemsSource = choices, SelectedItem = choices.FirstOrDefault(c => c.Id == _selectedPlan) ?? choices[0], HorizontalAlignment = HorizontalAlignment.Stretch };
        _selectedPlan = ((EntityChoice)picker.SelectedItem).Id;
        var body = new ContentControl();
        void Selected()
        {
            _selectedPlan = (picker.SelectedItem as EntityChoice)?.Id ?? ""; var plan = plans.First(p => ScheduleData.S(p, "id") == _selectedPlan);
            var actions = NativeLayout.Row();
            if (ScheduleData.S(plan, "day") == DateTime.Now.DayOfWeek.ToString()) actions.Children.Add(Action("Χρήση στο Live σήμερα", async () => { Services.Session["live_plan"] = new JsonObject { ["plan_id"] = _selectedPlan, ["day"] = ScheduleData.S(plan,"day"), ["date"] = DateTime.Now.ToString("yyyy-MM-dd") }; Services.SaveSession(); await Services.RequestNavigationAsync("live"); }));
            actions.Children.Add(Action("Επεξεργασία έκτακτου", async () =>
            {
                await Discard(); _editing = plan.DeepClone().AsObject();
                _day.SelectedItem = _day.ItemsSource!.Cast<EntityChoice>().FirstOrDefault(d => d.Id == ScheduleData.S(plan,"day"));
                void Copy(string key, HashSet<string> target) { target.Clear(); foreach(var id in plan[key] as JsonArray ?? []) if(id is not null)target.Add(id.ToString()); }
                _teacherPeriods.Clear();
                foreach (var pair in plan["absent_teacher_periods"] as JsonObject ?? new())
                    _teacherPeriods[pair.Key] = (pair.Value as JsonArray ?? []).Select(p => (int)p!).ToHashSet();
                _allowDayExtension = ScheduleData.B(plan, "allow_day_extension");
                Copy("absent_teacher_ids",_teachers);Copy("absent_section_ids",_sections);Copy("unavailable_room_ids",_rooms);
                RestoreEmergencySolver(plan);SelectEmergencyBudget(plan);_note.Text=(plan["feedback_history"] as JsonArray)?.LastOrDefault()?.ToString()??"";await ReloadAsync();
            }));
            actions.Children.Add(Action("Επεξεργασία ωρών επιλεγμένου έκτακτου",async()=>{await new ScheduleEditorDialog(Services,School,_selectedPlan).ShowAsync();await ReloadAsync();}));
            actions.Children.Add(Action("Εξαγωγή επιλεγμένου έκτακτου σε Excel",()=>Export(plan)));
            body.Content = new StackPanel { Spacing = 14, Children = { actions, PlanSummary(plan),PlanGrid(plan),
                new Expander{Header="Προτάσεις βαρών για το επιλεγμένο έκτακτο",Content=Action("Προτάσεις βαρών",()=>new ScheduleWeightRecommendationsDialog(Services,Array.Empty<string>(),_selectedPlan).ShowAsync())},
                Action("Διαγραφή Έκτακτου",async()=>{if(await Services.Dialogs.ConfirmAsync("Διαγραφή Έκτακτου","Να διαγραφεί αυτό το έκτακτο πρόγραμμα;")){await Command("delete-emergency-plan",new(){["id"]=_selectedPlan});await ReloadAsync();}}) } };
        }
        picker.SelectionChanged += (_, _) => Selected(); Selected();
        _saved.Content = Card("Αποθηκευμένα Έκτακτα Προγράμματα", new StackPanel { Spacing = 14, Children = { picker, body } });
    }
    private string Names(JsonObject plan,string key,string collection)=>string.Join(", ",(plan[key] as JsonArray??[]).Select(id=>ScheduleData.Name(School,collection,id?.ToString()??"")));
    private Control PlanGrid(JsonObject plan)
    {
        var grid=new ContentControl();void Render()=>grid.Content=new DayTimetableGrid(School,plan,_viewScope,_compact);Render();
        return new StackPanel{Spacing=10,Children={Ui.Secondary("Ημερήσιο πρόγραμμα — "+ScheduleData.DayLabel(ScheduleData.S(plan,"day"))),NativeLayout.Row(
            NativeLayout.Segments([("section","Ανά Τμήμα"),("teacher","Ανά Καθηγητή")],_viewScope,value=>{_viewScope=value;Render();}),
            NativeLayout.Segments([("analytic","Αναλυτική"),("compact","Συνοπτική")],_compact?"compact":"analytic",value=>{_compact=value=="compact";Render();})),grid}};
    }
}
