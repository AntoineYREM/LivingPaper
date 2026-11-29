using LivingPaper.Domain;

namespace LivingPaper.Application;

// The outcome of keeping a model: it was saved (Kept), or refused (Errors, or Connection for a typed model that answers no
// call). A kept model may come with a failed Connection: it was tried for vectorization, failed, and was not chosen.
public sealed record KeepResult(LlmProviderSummary? Kept, IReadOnlyList<FieldError> Errors, ConnectionTestResult? Connection)
{
    public bool Succeeded => Kept is not null;
}
