namespace SchoolScheduleAI.Models;

public sealed class AssistantMessage
{
    public string Id { get; set; } = Guid.NewGuid().ToString("N");
    public string Role { get; set; } = "assistant";
    public string Content { get; set; } = "";
    public DateTimeOffset CreatedAt { get; set; } = DateTimeOffset.Now;
    public double FontScale { get; set; } = 1.0;
    public List<AssistantAttachment> Attachments { get; } = [];
}

public sealed class AssistantAttachment
{
    public string Path { get; set; } = "";
    public string Name => System.IO.Path.GetFileName(Path);
}
