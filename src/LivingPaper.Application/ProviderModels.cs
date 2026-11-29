namespace LivingPaper.Application;

// The models a provider offers. Failure: why the list could not be had (NoModelList: it has none, a model is then typed).
public sealed record ProviderModels(ProviderSummary Provider, IReadOnlyList<CatalogModel> Models, ConnectionFailure? Failure, int? HttpStatus);
