using LivingPaper.Domain;

namespace LivingPaper.Application;

// A model of the list of a provider. Id is the name the provider knows it by. The rest is what the provider said of it,
// all optional (most lists give names only): a name to show, what it does, how much it can read at once (in tokens) and its
// price (in dollars for a million tokens).
public sealed record CatalogModel(string Id)
{
    public string? Label { get; init; }

    public ModelKind Kind { get; init; }

    public int? Context { get; init; }

    public decimal? InputPrice { get; init; }

    public decimal? OutputPrice { get; init; }
}
