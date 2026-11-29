namespace LivingPaper.Application;

// What the settings page needs to show, with no key. Providers: the kept models. Accounts: the providers they come from.
// IsAnalysisEnabled and IsChatEnabled are false until a usable model is chosen, for instance after the chosen one was
// deleted: the pages that analyze books and chat then say so.
// EmbeddingProviderId: the model for vectorization, which is optional.
public sealed record LlmSettingsView(
    IReadOnlyList<LlmProviderSummary> Providers,
    string? AnalysisProviderId,
    string? ChatProviderId,
    bool IsAnalysisEnabled,
    bool IsChatEnabled,
    string? EmbeddingProviderId = null)
{
    public IReadOnlyList<ProviderSummary> Accounts { get; init; } = [];

    // A use with no model: the next model kept fills it, if it can.
    public bool HasEmptyChoice => AnalysisProviderId is null || ChatProviderId is null || EmbeddingProviderId is null;
}
