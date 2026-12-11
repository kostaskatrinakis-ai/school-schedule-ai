using System.Diagnostics;
using System.Text.Json.Nodes;

namespace SchoolScheduleAI.Services;

/// <summary>One cancellable search, shared by the engine and its progress window.</summary>
public sealed class SolverOperation : IDisposable
{
    private readonly object _gate = new();
    private readonly Stopwatch _clock = Stopwatch.StartNew();
    private readonly CancellationTokenSource _cancellation;
    private string _activity;
    private double _budgetSeconds;
    private bool _completed;

    public string Title { get; }
    public string Description { get; }
    public CancellationToken Token => _cancellation.Token;
    public event EventHandler? Changed;

    private SolverOperation(string title, string description, double budgetSeconds, CancellationToken token)
    {
        Title = title;
        Description = description;
        _activity = description;
        _budgetSeconds = budgetSeconds;
        _cancellation = CancellationTokenSource.CreateLinkedTokenSource(token);
    }

    internal static SolverOperation? Create(string command, double budgetSeconds, CancellationToken token)
    {
        var copy = command switch
        {
            "generate-schedule" or "generate-schedule-candidate" => (
                "Δημιουργία προγράμματος…", "Έλεγχος δεδομένων και αναζήτηση έγκυρου εβδομαδιαίου προγράμματος."),
            "optimize-schedule-candidate" or "improve-unlocked-teachers" => (
                "Βελτίωση προγράμματος…", "Αναζήτηση καλύτερης κάλυψης προτιμήσεων και ήπιων περιορισμών, με διατήρηση των υποχρεωτικών κανόνων και των κλειδωμένων τοποθετήσεων."),
            "refine-schedule-candidate" => (
                "Βελτίωση πρότασης…", "Έλεγχος των οδηγιών σου και αναζήτηση καλύτερης πρότασης."),
            "generate-emergency-schedule" or "generate-emergency-schedule-candidate" => (
                "Δημιουργία έκτακτου προγράμματος…", "Ανακατανομή των μαθημάτων της ημέρας με βάση τις απουσίες και τη διαθεσιμότητα."),
            "refine-emergency-schedule-candidate" => (
                "Βελτίωση έκτακτου προγράμματος…", "Αναζήτηση καλύτερης πρότασης για τη συγκεκριμένη ημέρα."),
            "reoptimize-around-moves" or "editor-optimize" => (
                "Βελτίωση προγράμματος…", "Έλεγχος των αλλαγών και ανακατανομή των διαθέσιμων μαθημάτων."),
            _ => (null, null)
        };
        return copy.Item1 is null ? null : new SolverOperation(copy.Item1, copy.Item2!, budgetSeconds, token);
    }

    public SolverProgressSnapshot Snapshot()
    {
        lock (_gate)
            return new(Title, _activity, _clock.Elapsed, _budgetSeconds,
                _cancellation.IsCancellationRequested, _completed);
    }

    internal void Report(JsonObject progress)
    {
        lock (_gate)
        {
            if (_completed) return;
            var activity = progress["activity"]?.ToString() ?? progress["message"]?.ToString();
            if (!string.IsNullOrWhiteSpace(activity)) _activity = activity;
            if (double.TryParse(progress["budget_seconds"]?.ToString(),
                    System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture,
                    out var budget) && double.IsFinite(budget) && budget > 0) _budgetSeconds = budget;
        }
        Changed?.Invoke(this, EventArgs.Empty);
    }

    public void RequestCancellation()
    {
        lock (_gate)
        {
            if (_completed || _cancellation.IsCancellationRequested) return;
            _cancellation.Cancel();
        }
        Changed?.Invoke(this, EventArgs.Empty);
    }

    internal void Complete()
    {
        lock (_gate)
        {
            if (_completed) return;
            _completed = true;
            _clock.Stop();
        }
        Changed?.Invoke(this, EventArgs.Empty);
    }

    public void Dispose() { Complete(); _cancellation.Dispose(); }
}

public sealed record SolverProgressSnapshot(string Title, string Activity, TimeSpan Elapsed,
    double BudgetSeconds, bool IsCancelling, bool IsCompleted);
