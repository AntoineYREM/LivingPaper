namespace LivingPaper.Application;

// A provider the settings page proposes, so that the user pastes a key and nothing else. AsksAddress: the address is shown
// and can be changed (a server of one's own). Only providers that were tested are named.
public sealed record ProviderPreset(string Id, string Name, string BaseUrl, bool NeedsKey, bool AsksName, bool AsksAddress);

public static class ProviderPresets
{
    public static readonly ProviderPreset OpenRouter = new("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", NeedsKey: true, AsksName: false, AsksAddress: false);

    public static readonly ProviderPreset OpenAi = new("openai", "OpenAI", "https://api.openai.com/v1", NeedsKey: true, AsksName: false, AsksAddress: false);

    public static readonly ProviderPreset Ollama = new("ollama", "Ollama", "http://localhost:11434/v1", NeedsKey: false, AsksName: false, AsksAddress: true);

    public static readonly ProviderPreset Other = new("other", "Other", string.Empty, NeedsKey: false, AsksName: true, AsksAddress: true);

    public static IReadOnlyList<ProviderPreset> All { get; } = [OpenRouter, OpenAi, Ollama, Other];

    public static ProviderPreset? Find(string? id) => All.FirstOrDefault(preset => preset.Id == id);

    // The preset that has this address (a final slash left aside), or null.
    public static ProviderPreset? At(string baseUrl) => All.FirstOrDefault(
        preset => preset.BaseUrl.Length > 0 && string.Equals(preset.BaseUrl, baseUrl?.Trim().TrimEnd('/'), StringComparison.OrdinalIgnoreCase));
}
