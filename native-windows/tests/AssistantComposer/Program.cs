using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Input;
using Avalonia.Themes.Fluent;
using Avalonia.Threading;
using SchoolScheduleAI.Views.Assistant;

AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
Application.Current!.Styles.Add(new FluentTheme());

var input = new TextBox { AcceptsReturn = true };
var sent = new List<string>();
AssistantComposerKeyboard.Attach(input, () => { sent.Add(input.Text ?? ""); input.Text = ""; });
var window = new Window { Content = input };
window.Show();
input.Focus();
Dispatcher.UIThread.RunJobs();

void Press(RawInputModifiers modifiers)
{
    window.KeyPress(Key.Enter, modifiers, PhysicalKey.Enter, "\r");
    window.KeyRelease(Key.Enter, modifiers, PhysicalKey.Enter, "\r");
    Dispatcher.UIThread.RunJobs();
}
void Check(bool condition, string message)
{
    if (!condition) throw new Exception(message);
}

input.Text = "Δοκιμή αποστολής";
input.CaretIndex = input.Text.Length;
Press(RawInputModifiers.None);
Check(sent.SequenceEqual(new[] { "Δοκιμή αποστολής" }), "Enter must send exactly once.");
Check(input.Text == "", "Enter must leave no trailing newline after sending.");

input.Text = "Πρώτη γραμμή";
input.CaretIndex = input.Text.Length;
Press(RawInputModifiers.Shift);
Check(sent.Count == 1, "Shift+Enter must not send.");
Check(input.Text!.Replace("\r\n", "\n") == "Πρώτη γραμμή\n", "Shift+Enter must insert a newline.");
input.Text += "Δεύτερη γραμμή";
var multiline = input.Text;
Press(RawInputModifiers.None);
Check(sent.Count == 2 && sent[1] == multiline, "Enter must preserve multiline message content.");
Check(input.Text == "", "Multiline send must clear the composer without adding a newline.");

input.Text = "Ctrl+Enter";
Press(RawInputModifiers.Control);
Check(sent.Count == 3 && sent[2] == "Ctrl+Enter", "Ctrl+Enter must still send once.");
input.Text = "Συνεχίζω";
input.CaretIndex = input.Text.Length;
window.KeyTextInput("!");
Check(sent.Count == 3 && input.Text == "Συνεχίζω!", "Normal text input must remain unaffected.");
window.Close();
Console.WriteLine("PASS: Enter and Ctrl+Enter send once; Shift+Enter inserts a newline; multiline content and normal typing preserved.");
