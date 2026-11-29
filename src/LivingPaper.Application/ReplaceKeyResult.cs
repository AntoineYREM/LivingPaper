using LivingPaper.Domain;

namespace LivingPaper.Application;

// The outcome of replacing the key of a provider. The old key stays unless it succeeded.
public sealed record ReplaceKeyResult(IReadOnlyList<FieldError> Errors, ConnectionFailure? Failure, int? HttpStatus)
{
    public bool Succeeded => Errors.Count == 0 && Failure is null;
}
