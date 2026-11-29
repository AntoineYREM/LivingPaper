namespace LivingPaper.Domain;

// A model the user kept from a provider. Model is the name the provider knows it by. The rest is what the provider said of
// it when it was kept, all optional: a name to show, what it does, how much it can read at once (in tokens) and its price
// (in dollars for a million tokens).
public sealed record KeptModel(string Id, string AccountId, string Model)
{
    public string? Label { get; init; }

    public ModelKind Kind { get; init; }

    public int? Context { get; init; }

    public decimal? InputPrice { get; init; }

    public decimal? OutputPrice { get; init; }
}
