using LivingPaper.Domain;

namespace LivingPaper.Application;

// A kept model as the settings page shows it, with the name and address of its provider (AccountId). It never carries the
// key: the key goes from the browser to the server when the provider is connected, and never back. HasKey tells whether one
// is saved; KeyUnreadable that it was saved but can no longer be decrypted (the encryption keys of the application were
// lost), so it must be replaced.
public sealed record LlmProviderSummary(string Id, string Name, string BaseUrl, string Model, bool HasKey, bool KeyUnreadable)
{
    public string AccountId { get; init; } = string.Empty;

    // The name the provider gives the model, when it gives one.
    public string? Label { get; init; }

    public ModelKind Kind { get; init; }

    public int? Context { get; init; }

    public decimal? InputPrice { get; init; }

    public decimal? OutputPrice { get; init; }

    public string DisplayName => Label ?? Model;
}
