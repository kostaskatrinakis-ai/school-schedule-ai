using SchoolScheduleAI.Services;

var passed = 0;
void Check(bool value) { if (!value) throw new Exception("Engine response regression"); passed++; }
string Failure(string output, int exitCode)
{
    try { EngineResponse.Parse(output, exitCode); throw new Exception("Expected failure"); }
    catch (Exception e) when (e is InvalidOperationException or InvalidDataException) { return e.Message; }
}
Check(EngineResponse.Parse("{\"status\":\"ok\",\"saved\":true}", 0)["saved"]!.GetValue<bool>());
Check(EngineResponse.Parse("progress line\n{\"status\":\"ok\"}\n", 0)["status"]!.ToString() == "ok");
Check(Failure("", 2) == EngineResponse.UnexpectedReply);
Check(Failure("usage: private/path/tool.py invalid choice", 2) == EngineResponse.UnexpectedReply);
Check(Failure("{\"status\":\"error\",\"message\":\"Traceback (most recent call last): private/path\"}", 1) == EngineResponse.UnexpectedReply);
Check(Failure("{\"status\":\"error\",\"errors\":[\"Επίλεξε πρώτα εκπαιδευτικό.\"]}", 1) == "Επίλεξε πρώτα εκπαιδευτικό.");
Check(EngineResponse.Parse("{\"status\":\"error\",\"message\":\"Χρειάζεται διόρθωση.\"}", 0)["message"]!.ToString() == "Χρειάζεται διόρθωση.");
var screenshotError = """
{
  "status": "error",
  "saved": false,
  "errors": [
    "Ο εκπαιδευτικός Κωνσταντίνος έχει ήδη δήλωση άλλου σχολείου την Πέμπτη, 2η ώρα.\nΔιόρθωσε τις υπάρχουσες ώρες."
  ]
}
""";
var visibleError = Failure(screenshotError, 1);
Check(visibleError == "Ο εκπαιδευτικός Κωνσταντίνος έχει ήδη δήλωση άλλου σχολείου την Πέμπτη, 2η ώρα.\nΔιόρθωσε τις υπάρχουσες ώρες.");
Check(!visibleError.Contains("status") && !visibleError.Contains("{") && !visibleError.Contains("saved"));
Console.WriteLine($"Engine response checks passed: {passed}");
