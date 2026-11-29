using LivingPaper.Domain;

namespace LivingPaper.Application;

// The outcome of connecting a provider: it was saved (Provider), or fields must be fixed (Errors), or the provider did not
// accept the address or the key (Failure). Nothing of it carries the key.
public sealed record ConnectResult(ProviderSummary? Provider, IReadOnlyList<FieldError> Errors, ConnectionFailure? Failure, int? HttpStatus)
{
    public bool Succeeded => Provider is not null;
}
