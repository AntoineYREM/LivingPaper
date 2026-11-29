using LivingPaper.Domain;

namespace LivingPaper.Application;

public enum ModelFilter
{
    All,
    Chat,
    Embedding,
}

// Hidden: the models that match but whose context is too small to be used.
public sealed record ModelSearchResult(IReadOnlyList<CatalogModel> Models, int Hidden);

// Searching the list of a provider: every word of the query in the name or the id, the kind asked for, the free ones only.
// A model too small to be used is left out and counted; one the user kept is always shown, first.
public static class ModelSearch
{
    public static ModelSearchResult Find(
        IReadOnlyList<CatalogModel> models, IReadOnlyCollection<string> kept, string? query, ModelFilter filter, bool freeOnly)
    {
        ArgumentNullException.ThrowIfNull(models);
        ArgumentNullException.ThrowIfNull(kept);
        var words = (query ?? string.Empty).Split(' ', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var asked = models.Where(model =>
            OfTheKind(model, filter)
            && (!freeOnly || IsFree(model))
            && words.All(word => $"{model.Label} {model.Id}".Contains(word, StringComparison.OrdinalIgnoreCase))).ToList();
        var shown = asked.Where(model => kept.Contains(model.Id) || Usable(model, filter)).ToList();
        // Stable: the order of the provider stays, the kept ones come first.
        return new ModelSearchResult([.. shown.OrderByDescending(model => kept.Contains(model.Id))], asked.Count - shown.Count);
    }

    public static bool IsFree(CatalogModel model)
    {
        ArgumentNullException.ThrowIfNull(model);
        return model.InputPrice == 0 && (model.OutputPrice ?? 0) == 0;
    }

    private static bool OfTheKind(CatalogModel model, ModelFilter filter) => filter switch
    {
        ModelFilter.Chat => model.Kind != ModelKind.Embedding,
        ModelFilter.Embedding => model.Kind != ModelKind.Chat,
        _ => true,
    };

    private static bool Usable(CatalogModel model, ModelFilter filter) => filter switch
    {
        ModelFilter.Chat => ModelRequirements.Fits(model.Kind, model.Context, ModelUse.Chat),
        ModelFilter.Embedding => ModelRequirements.Fits(model.Kind, model.Context, ModelUse.Embedding),
        _ => ModelRequirements.IsUsable(model.Kind, model.Context),
    };
}
