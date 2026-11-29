namespace LivingPaper.Application;

// A provider as the settings page shows it. It never carries the key (see LlmProviderSummary).
public sealed record ProviderSummary(string Id, string Name, string BaseUrl, bool HasKey, bool KeyUnreadable);
