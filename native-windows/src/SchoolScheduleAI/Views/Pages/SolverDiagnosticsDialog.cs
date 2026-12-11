using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using SchoolScheduleAI.Services;
using SchoolScheduleAI.ViewModels.Pages;
using System.Text.Json.Nodes;
namespace SchoolScheduleAI.Views.Pages;

public sealed class SolverDiagnosticsDialog
{
    private readonly AppServices _services;
    private readonly JsonObject? _diagnostics;
    public SolverDiagnosticsDialog(AppServices services, JsonObject? diagnostics){_services=services;_diagnostics=diagnostics;}
    public async Task ShowAsync()
    {
        var window=new Window{Title="Solver Diagnostics",Width=820,Height=640,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        window.Content=new ScrollViewer{Content=Build(),Margin=new Thickness(22)};
        await window.ShowFittedDialogAsync(_services.Dialogs.Owner!);
    }
    private Control Build()
    {
        var panel=new StackPanel{Spacing=12};
        panel.Children.Add(new TextBlock{Text="Solver Diagnostics",FontSize=20,FontWeight=Avalonia.Media.FontWeight.SemiBold});
        if(_diagnostics is null)
        {
            panel.Children.Add(new TextBlock{Text="Δεν υπάρχουν diagnostics. Τα μηνύματα του solver θα εμφανιστούν μετά από δημιουργία, βελτίωση ή βελτίωση πρότασης.",TextWrapping=Avalonia.Media.TextWrapping.Wrap,Classes={"secondary"}});
            return panel;
        }
        panel.Children.Add(new TextBlock{Text=$"Πηγή: {ScheduleData.S(_diagnostics,"source","—")} · {ScheduleData.S(_diagnostics,"captured_at","—")}",Classes={"secondary"},TextWrapping=Avalonia.Media.TextWrapping.Wrap});
        var messages=Messages(_diagnostics).ToArray();
        panel.Children.Add(new TextBlock{Text=$"{messages.Length} αποθηκευμένα μηνύματα από την τελευταία εκτέλεση",Classes={"secondary"}});
        if(messages.Length==0)panel.Children.Add(new TextBlock{Text="Δεν επιστράφηκαν ξεχωριστά diagnostic μηνύματα. Η πλήρης απόκριση εμφανίζεται παρακάτω.",TextWrapping=Avalonia.Media.TextWrapping.Wrap});
        foreach(var message in messages)panel.Children.Add(new Border{Classes={"card"},Child=new TextBlock{Text=message,TextWrapping=Avalonia.Media.TextWrapping.Wrap}});
        if(_diagnostics["result"] is { } result)panel.Children.Add(new Expander{Header="Πλήρης απόκριση solver",IsExpanded=messages.Length==0,Content=ReportView.Build(result)});
        if(_diagnostics["error"] is { } error)panel.Children.Add(new Expander{Header="Σφάλμα εκτέλεσης",IsExpanded=true,Content=ReportView.Build(error)});
        return panel;
    }
    private static IEnumerable<string> Messages(JsonObject root)
    {
        if(root["result"] is JsonObject result)
        {
            foreach(var key in new[]{"solver_diagnostics","diagnostics","warnings","errors","messages"})
                foreach(var text in Texts(result[key]))yield return text;
            foreach(var text in Texts(result["candidate"]?["diagnostics"]))yield return text;
            var message=ScheduleData.S(result,"message");if(message.Length>0)yield return message;
        }
        if(root["error"] is JsonObject error)
        {
            foreach(var text in Texts(error["errors"]))yield return text;
            foreach(var text in Texts(error["warnings"]))yield return text;
            var message=ScheduleData.S(error,"message");if(message.Length>0)yield return message;
        }
        else
        {
            var message=ScheduleData.S(root,"error");if(message.Length>0)yield return message;
        }
    }
    private static IEnumerable<string> Texts(JsonNode? node)
    {
        if(node is JsonArray array)foreach(var item in array){var text=item?.ToString();if(!string.IsNullOrWhiteSpace(text))yield return text;}
        else if(node is JsonValue value){var text=value.ToString();if(!string.IsNullOrWhiteSpace(text))yield return text;}
    }
}
