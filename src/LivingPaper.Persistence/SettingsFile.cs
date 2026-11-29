using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace LivingPaper.Persistence;

// The shape of data/settings.json: the user's providers, the models kept from them and which ones are chosen. The keys are
// only ever there encrypted (protectedApiKey). Kept apart from the Domain so the format can change with its schemaVersion.
// Version 1 (until 0.7.0) had no "models": each entry of "providers" was one model with its own address and key, and the
// choices were named "...ProviderId". It is still read.
internal sealed class SettingsFile
{
    public const int CurrentSchemaVersion = 2;

    public const int FirstSchemaVersion = 1;

    public static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    public int SchemaVersion { get; set; }

    public List<ProviderEntry>? Providers { get; set; }

    public List<ModelEntry>? Models { get; set; }

    public string? AnalysisModelId { get; set; }

    public string? ChatModelId { get; set; }

    public string? EmbeddingModelId { get; set; }

    // Version 1 only.
    public string? AnalysisProviderId { get; set; }

    public string? ChatProviderId { get; set; }

    public string? EmbeddingProviderId { get; set; }
}

internal sealed class ProviderEntry
{
    public string? Id { get; set; }

    public string? Name { get; set; }

    public string? BaseUrl { get; set; }

    // Version 1 only: the model of the entry.
    public string? Model { get; set; }

    // Never the key itself. Absent when the provider has no key.
    public string? ProtectedApiKey { get; set; }
}

internal sealed class ModelEntry
{
    public string? Id { get; set; }

    public string? ProviderId { get; set; }

    public string? Model { get; set; }

    public string? Label { get; set; }

    // "chat" or "embedding"; absent when the provider did not say.
    public string? Kind { get; set; }

    public int? Context { get; set; }

    // Dollars for a million tokens.
    public decimal? InputPrice { get; set; }

    public decimal? OutputPrice { get; set; }
}
