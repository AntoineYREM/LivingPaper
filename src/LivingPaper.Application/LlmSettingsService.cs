using System.Collections.Concurrent;
using LivingPaper.Domain;

namespace LivingPaper.Application;

// The use cases of the settings page: list the language models, add one, delete one, and choose the one for analyzing books,
// the one for chatting and, optionally, the one for vectorization.
// A model is added in two steps (PAPER-26): "get the models" asks the provider for its list, which proves that the address
// and the key work, and keeps the draft, key included, in memory; "save" stores the model the user chose, with no other test.
// A provider with no list of models keeps the older way: the user types the model, and a connection test runs before saving:
// a chat call, then, if it fails, an embedding call; one success is enough.
// A new model fills the uses that have no model. While there is one, it is tried to know which: vectorization alone when it
// refuses to chat and can vectorize, analysis and chat in every other case (a slow model is never taken for an embedding
// model).
// Changes are made one at a time (a lock around load, change, save) so two requests never overwrite each other. The
// connection test and the list, which can take seconds, are made outside the lock.
// A key is only ever returned by the Get...ProviderAsync methods, for the server to call the model.
// The list of a provider is remembered in memory for a quarter of an hour, so that searching it asks the provider once.
public sealed class LlmSettingsService(
    ILlmSettingsRepository repository, ILlmConnectionTester tester, IModelCatalog catalog, PendingProviderStore pending, TimeProvider? clock = null)
    : IDisposable
{
    public static readonly TimeSpan ListLifetime = TimeSpan.FromMinutes(15);

    private readonly SemaphoreSlim _lock = new(1, 1);
    private readonly TimeProvider _clock = clock ?? TimeProvider.System;
    private readonly ConcurrentDictionary<string, RememberedList> _lists = new(StringComparer.Ordinal);

    public async Task<LlmSettingsView> GetAsync(CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        return new LlmSettingsView(
            [.. settings.Providers.Select(provider => Summarize(provider, settings))],
            settings.AnalysisProviderId,
            settings.ChatProviderId,
            settings.IsAnalysisEnabled,
            settings.IsChatEnabled,
            settings.EmbeddingProviderId)
        {
            Accounts = [.. settings.Accounts.Select(account => Summarize(account, settings))],
        };
    }

    // Asks the provider for its models, which proves that the address and the key work, then saves it with no model. A
    // provider with no list is saved too: the model the user types is tested when it is kept.
    public async Task<ConnectResult> ConnectAsync(LlmProviderDraft draft, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(draft);
        var normalized = draft.Normalized();
        var errors = ValidateAccount(normalized, await repository.LoadAsync(cancellationToken).ConfigureAwait(false));
        if (errors.Count > 0)
        {
            return new ConnectResult(null, errors, null, null);
        }

        var list = await catalog.ListAsync(normalized.BaseUrl!, normalized.ApiKey!, cancellationToken).ConfigureAwait(false);
        if (list.Failure is { } failure && failure != ConnectionFailure.NoModelList)
        {
            return new ConnectResult(null, [], failure, list.HttpStatus);
        }

        var account = new ProviderAccount(Guid.NewGuid().ToString("N"), normalized.Name!, normalized.BaseUrl!, normalized.ApiKey!);
        ProviderSummary? added = null;
        await ChangeAsync(
            settings =>
            {
                // Read again: the settings may have changed while the provider was asked.
                errors = ValidateAccount(normalized, settings);
                if (errors.Count > 0)
                {
                    return false;
                }

                settings.AddAccount(account);
                added = Summarize(account, settings);
                return true;
            },
            cancellationToken).ConfigureAwait(false);
        if (added is not null && list.Success)
        {
            Remember(account, list.Models);
        }

        return new ConnectResult(added, errors, null, null);
    }

    // refresh: ask the provider again. Null when there is no such provider.
    public async Task<ProviderModels?> GetModelsAsync(string accountId, bool refresh, CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        if (settings.Accounts.FirstOrDefault(candidate => candidate.Id == accountId) is not { } account)
        {
            return null;
        }

        var summary = Summarize(account, settings);
        return summary.KeyUnreadable
            ? new ProviderModels(summary, [], null, null)
            : await ListOfAsync(account, summary, refresh, cancellationToken).ConfigureAwait(false);
    }

    // Keeps a model of the list of a provider. Null when there is no such provider. It fills the uses that have no model: a
    // model for vectorization is tried first, and one of unknown kind is tried to know whether it chats or only vectorizes.
    public async Task<KeepResult?> KeepAsync(string accountId, string? model, CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        if (settings.Accounts.FirstOrDefault(candidate => candidate.Id == accountId) is not { } account)
        {
            return null;
        }

        if (AlreadyKept(settings, accountId, model) is { } kept)
        {
            return new KeepResult(kept, [], null);
        }

        var list = await ListOfAsync(account, Summarize(account, settings), refresh: false, cancellationToken).ConfigureAwait(false);
        if (list.Models.FirstOrDefault(candidate => candidate.Id == model) is not { } offered)
        {
            return list.Failure is { } failure && failure != ConnectionFailure.NoModelList
                ? new KeepResult(null, [], ConnectionTestResult.Failed(failure, list.HttpStatus))
                : Refused("model", LlmProviderErrors.NotInList);
        }

        var added = new KeptModel(Guid.NewGuid().ToString("N"), accountId, offered.Id)
        {
            Label = offered.Label,
            Kind = offered.Kind,
            Context = offered.Context,
            InputPrice = offered.InputPrice,
            OutputPrice = offered.OutputPrice,
        };
        var provider = new LlmProvider(added.Id, account.Name, account.BaseUrl, account.ApiKey, added.Model);
        var fill = true;
        ConnectionTestResult? refusal = null;
        if (added.Kind == ModelKind.Unknown && settings.HasEmptyChoice
            && await OnlyVectorizesAsync(provider, cancellationToken).ConfigureAwait(false))
        {
            added = added with { Kind = ModelKind.Embedding };
        }
        else if (added.Kind == ModelKind.Embedding && settings.EmbeddingProviderId is null && ModelRequirements.Fits(added, ModelUse.Embedding))
        {
            var test = await tester.TestEmbeddingAsync(provider, cancellationToken).ConfigureAwait(false);
            if (!test.Success)
            {
                (fill, refusal) = (false, test);
            }
        }

        return await SaveModelAsync(added, fill, refusal, cancellationToken).ConfigureAwait(false);
    }

    // For a provider with no list: the typed model is tried with a chat call, then an embedding call; one success is enough.
    // Null when there is no such provider.
    public async Task<KeepResult?> KeepTypedAsync(string accountId, string? model, CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        if (settings.Accounts.FirstOrDefault(candidate => candidate.Id == accountId) is not { } account)
        {
            return null;
        }

        var draft = new LlmProviderDraft(account.Name, account.BaseUrl, string.Empty, model).Normalized();
        var errors = LlmProviderValidator.Validate(draft, []).Where(error => error.Field == "model").ToList();
        if (errors.Count > 0)
        {
            return new KeepResult(null, errors, null);
        }

        if (AlreadyKept(settings, accountId, draft.Model) is { } kept)
        {
            return new KeepResult(kept, [], null);
        }

        var list = await ListOfAsync(account, Summarize(account, settings), refresh: false, cancellationToken).ConfigureAwait(false);
        if (list.Failure != ConnectionFailure.NoModelList)
        {
            return list.Failure is { } failure
                ? new KeepResult(null, [], ConnectionTestResult.Failed(failure, list.HttpStatus))
                : Refused("model", LlmProviderErrors.NotInList);
        }

        var added = new KeptModel(Guid.NewGuid().ToString("N"), accountId, draft.Model!);
        var provider = new LlmProvider(added.Id, account.Name, account.BaseUrl, account.ApiKey, added.Model);
        var chat = await tester.TestAsync(provider, cancellationToken).ConfigureAwait(false);
        if (!chat.Success)
        {
            // An unusable prompts file would fail the second test too.
            if (chat.Failure == ConnectionFailure.PromptFile
                || !(await tester.TestEmbeddingAsync(provider, cancellationToken).ConfigureAwait(false)).Success)
            {
                return new KeepResult(null, [], chat);
            }

            if (chat.IsRefusal)
            {
                added = added with { Kind = ModelKind.Embedding };
            }
        }

        return await SaveModelAsync(added, fill: true, null, cancellationToken).ConfigureAwait(false);
    }

    // False when there is no such model. Its provider stays.
    public Task<bool> DropAsync(string modelId, CancellationToken cancellationToken) =>
        ChangeAsync(settings => settings.RemoveModel(modelId), cancellationToken);

    // The provider, its key and its models. False when there is no such provider.
    public async Task<bool> DeleteProviderAsync(string accountId, CancellationToken cancellationToken)
    {
        var deleted = await ChangeAsync(settings => settings.RemoveAccount(accountId), cancellationToken).ConfigureAwait(false);
        _lists.TryRemove(accountId, out _);
        return deleted;
    }

    // The new key is saved once the provider accepted it. Null when there is no such provider.
    public async Task<ReplaceKeyResult?> ReplaceKeyAsync(string accountId, string? apiKey, CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        if (settings.Accounts.FirstOrDefault(candidate => candidate.Id == accountId) is not { } account)
        {
            return null;
        }

        var draft = new LlmProviderDraft(account.Name, account.BaseUrl, apiKey, null).Normalized();
        var errors = LlmProviderValidator.Validate(draft, [], includeModel: false).Where(error => error.Field == "apiKey").ToList();
        if (errors.Count > 0)
        {
            return new ReplaceKeyResult(errors, null, null);
        }

        var list = await catalog.ListAsync(account.BaseUrl, draft.ApiKey!, cancellationToken).ConfigureAwait(false);
        if (list.Failure is { } failure && failure != ConnectionFailure.NoModelList)
        {
            return new ReplaceKeyResult([], failure, list.HttpStatus);
        }

        if (!await ChangeAsync(current => current.ReplaceKey(accountId, draft.ApiKey!), cancellationToken).ConfigureAwait(false))
        {
            return null;
        }

        if (list.Success)
        {
            Remember(account with { ApiKey = draft.ApiKey! }, list.Models);
        }

        return new ReplaceKeyResult([], null, null);
    }

    // The way for a provider with no list of models: the model is typed, tested with a real call, then saved.
    public async Task<AddProviderResult> AddAsync(LlmProviderDraft draft, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(draft);
        var normalized = draft.Normalized();

        var errors = Validate(normalized, await repository.LoadAsync(cancellationToken).ConfigureAwait(false));
        if (errors.Count > 0)
        {
            return new AddProviderResult(null, errors, null);
        }

        var provider = new LlmProvider(Guid.NewGuid().ToString("N"), normalized.Name!, normalized.BaseUrl!, normalized.ApiKey!, normalized.Model!);
        var chat = await tester.TestAsync(provider, cancellationToken).ConfigureAwait(false);
        var onlyVectorizes = false;
        if (!chat.Success)
        {
            // An unusable prompts file would fail the second test too.
            if (chat.Failure == ConnectionFailure.PromptFile
                || !(await tester.TestEmbeddingAsync(provider, cancellationToken).ConfigureAwait(false)).Success)
            {
                return new AddProviderResult(null, [], chat);
            }

            onlyVectorizes = chat.IsRefusal;
        }

        return await SaveAsync(normalized, provider, onlyVectorizes, cancellationToken).ConfigureAwait(false);
    }

    // Step 1: asks the provider for its models and keeps the draft. Nothing is saved.
    public async Task<FetchModelsResult> FetchModelsAsync(LlmProviderDraft draft, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(draft);
        var normalized = draft.Normalized();

        var errors = Validate(normalized, await repository.LoadAsync(cancellationToken).ConfigureAwait(false), includeModel: false);
        if (errors.Count > 0)
        {
            return new FetchModelsResult(null, errors, null, null);
        }

        var list = await catalog.ListAsync(normalized.BaseUrl!, normalized.ApiKey!, cancellationToken).ConfigureAwait(false);
        if (list.Success)
        {
            var models = list.Models.Select(model => model.Id).Order(StringComparer.OrdinalIgnoreCase).ToList();
            return new FetchModelsResult(pending.Add(normalized.Name!, normalized.BaseUrl!, normalized.ApiKey!, models), [], null, null);
        }

        if (list.Failure == ConnectionFailure.NoModelList)
        {
            // No list: the draft is kept with no model, and the user types one (the connection test runs when saving).
            return new FetchModelsResult(pending.Add(normalized.Name!, normalized.BaseUrl!, normalized.ApiKey!, []), [], null, null);
        }

        return new FetchModelsResult(null, [], list.Failure, list.HttpStatus);
    }

    // The draft for the page, without its key. Null when there is none (unknown, expired or already saved).
    public PendingProviderView? GetPending(string? id) => pending.Get(id);

    // Step 2: saves the model the user chose. Null when the draft is gone (expired, or the application restarted): the user
    // starts again. The model must be one of those the provider offered; it is saved whatever a test would say, since the
    // list proved the key. It is tried only when a use has no model, to know whether it can fill it.
    // Without a list (the provider has none), the model typed by the user goes through the connection test. A refused choice
    // keeps the draft, so the user can choose again; a saved model removes it, and the key with it.
    public async Task<AddProviderResult?> AddFetchedAsync(string? id, string? model, CancellationToken cancellationToken)
    {
        if (pending.Take(id) is not var (view, apiKey))
        {
            return null;
        }

        var chosen = model?.Trim() ?? string.Empty;
        AddProviderResult result;
        if (!view.CanChooseFromList)
        {
            result = await AddAsync(new LlmProviderDraft(view.Name, view.BaseUrl, apiKey, chosen), cancellationToken).ConfigureAwait(false);
        }
        else if (!view.Models.Contains(chosen, StringComparer.Ordinal))
        {
            var code = chosen.Length == 0 ? LlmProviderErrors.Required : LlmProviderErrors.NotInList;
            return new AddProviderResult(null, [new FieldError("model", code)], null);
        }
        else
        {
            var normalized = new LlmProviderDraft(view.Name, view.BaseUrl, apiKey, chosen);
            var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
            var errors = Validate(normalized, settings);
            if (errors.Count > 0)
            {
                return new AddProviderResult(null, errors, null);
            }

            var provider = new LlmProvider(Guid.NewGuid().ToString("N"), view.Name, view.BaseUrl, apiKey, chosen);
            var onlyVectorizes = settings.HasEmptyChoice
                && await OnlyVectorizesAsync(provider, cancellationToken).ConfigureAwait(false);
            result = await SaveAsync(normalized, provider, onlyVectorizes, cancellationToken).ConfigureAwait(false);
        }

        if (result.Succeeded)
        {
            pending.Remove(id);
        }

        return result;
    }

    // False when there is no such model. A deleted model that was chosen is unchosen; nothing is chosen in its place. Its
    // provider goes with it, key included, when it has no other model.
    public Task<bool> DeleteAsync(string id, CancellationToken cancellationToken) =>
        ChangeAsync(
            settings =>
            {
                var account = settings.Models.FirstOrDefault(model => model.Id == id)?.AccountId;
                if (account is null || !settings.RemoveModel(id))
                {
                    return false;
                }

                if (settings.Models.All(model => model.AccountId != account))
                {
                    settings.RemoveAccount(account);
                }

                return true;
            },
            cancellationToken);

    // id null: no model, which disables that use. False when there is no such model, or it cannot serve that use (a choice
    // already made is always accepted).
    public Task<bool> SelectForAnalysisAsync(string? id, CancellationToken cancellationToken) =>
        ChangeAsync(
            settings => MayChoose(settings, id, settings.AnalysisProviderId, ModelUse.Analysis) && TrySelect(() => settings.SelectForAnalysis(id)),
            cancellationToken);

    public Task<bool> SelectForChatAsync(string? id, CancellationToken cancellationToken) =>
        ChangeAsync(
            settings => MayChoose(settings, id, settings.ChatProviderId, ModelUse.Chat) && TrySelect(() => settings.SelectForChat(id)),
            cancellationToken);

    // Chooses the model for vectorization (null: none). A model that was not already chosen is tried first, and kept out
    // when it cannot vectorize: the previous choice then stays. Null when there is no such model.
    public async Task<ConnectionTestResult?> SelectForEmbeddingAsync(string? id, CancellationToken cancellationToken)
    {
        if (id is not null)
        {
            var current = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
            var provider = current.Providers.FirstOrDefault(candidate => candidate.Id == id);
            if (provider is null || !MayChoose(current, id, current.EmbeddingProviderId, ModelUse.Embedding))
            {
                return null;
            }

            if (id != current.EmbeddingProviderId)
            {
                var test = await tester.TestEmbeddingAsync(provider, cancellationToken).ConfigureAwait(false);
                if (!test.Success)
                {
                    return test;
                }
            }
        }

        // The model may have been deleted while it was tried.
        var saved = await ChangeAsync(settings => TrySelect(() => settings.SelectForEmbedding(id)), cancellationToken).ConfigureAwait(false);
        return saved ? ConnectionTestResult.Ok() : null;
    }

    // The model chosen for analyzing books, with its key, for the server to call. Null when none is chosen or its key
    // cannot be read: the analysis is then disabled.
    public async Task<LlmProvider?> GetAnalysisProviderAsync(CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        return settings.IsAnalysisEnabled ? settings.AnalysisProvider : null;
    }

    public async Task<LlmProvider?> GetChatProviderAsync(CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        return settings.IsChatEnabled ? settings.ChatProvider : null;
    }

    // Null when none is chosen or its key cannot be read.
    public async Task<LlmProvider?> GetEmbeddingProviderAsync(CancellationToken cancellationToken)
    {
        var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
        return settings.IsEmbeddingEnabled ? settings.EmbeddingProvider : null;
    }

    public void Dispose() => _lock.Dispose();

    private static bool MayChoose(LlmSettings settings, string? id, string? current, ModelUse use) =>
        id is null || id == current || (settings.Models.FirstOrDefault(model => model.Id == id) is { } chosen && ModelRequirements.Fits(chosen, use));

    private static KeepResult Refused(string field, string code) => new(null, [new FieldError(field, code)], null);

    private static LlmProviderSummary? AlreadyKept(LlmSettings settings, string accountId, string? model) =>
        settings.Models.FirstOrDefault(candidate => candidate.AccountId == accountId && candidate.Model == model) is { } kept
            ? Summarize(settings.Providers.First(provider => provider.Id == kept.Id), settings)
            : null;

    private async Task<KeepResult> SaveModelAsync(KeptModel model, bool fill, ConnectionTestResult? refusal, CancellationToken cancellationToken)
    {
        var result = Refused("model", LlmProviderErrors.NotInList); // What stays when the provider was deleted meanwhile.
        await ChangeAsync(
            settings =>
            {
                if (settings.Accounts.All(account => account.Id != model.AccountId))
                {
                    return false;
                }

                if (AlreadyKept(settings, model.AccountId, model.Model) is { } kept)
                {
                    result = new KeepResult(kept, [], null);
                    return false;
                }

                if (settings.Models.Count >= LlmProviderLimits.MaxModels)
                {
                    result = Refused(string.Empty, LlmProviderErrors.TooMany);
                    return false;
                }

                settings.Keep(model, fill);
                result = new KeepResult(Summarize(settings.Providers.First(provider => provider.Id == model.Id), settings), [], refusal);
                return true;
            },
            cancellationToken).ConfigureAwait(false);
        return result;
    }

    private async Task<ProviderModels> ListOfAsync(ProviderAccount account, ProviderSummary summary, bool refresh, CancellationToken cancellationToken)
    {
        if (!refresh
            && _lists.TryGetValue(account.Id, out var remembered)
            && remembered.ApiKey == account.ApiKey
            && _clock.GetUtcNow() - remembered.At <= ListLifetime)
        {
            return new ProviderModels(summary, remembered.Models, null, null);
        }

        var list = await catalog.ListAsync(account.BaseUrl, account.ApiKey, cancellationToken).ConfigureAwait(false);
        if (list.Success)
        {
            Remember(account, list.Models);
        }
        else
        {
            // What was remembered may no longer be true: the provider is asked again next time.
            _lists.TryRemove(account.Id, out _);
        }

        return new ProviderModels(summary, list.Models, list.Failure, list.HttpStatus);
    }

    private void Remember(ProviderAccount account, IReadOnlyList<CatalogModel> models) =>
        _lists[account.Id] = new RememberedList(account.ApiKey, models, _clock.GetUtcNow());

    private static IReadOnlyList<FieldError> ValidateAccount(LlmProviderDraft normalized, LlmSettings settings) =>
        settings.Accounts.Count >= LlmProviderLimits.MaxProviders
            ? [new FieldError(string.Empty, LlmProviderErrors.TooMany)]
            : LlmProviderValidator.Validate(normalized, settings.Accounts.Select(account => account.Name), includeModel: false);

    private static ProviderSummary Summarize(ProviderAccount account, LlmSettings settings) => new(
        account.Id,
        account.Name,
        account.BaseUrl,
        HasKey: account.ApiKey.Length > 0,
        KeyUnreadable: settings.UnreadableAccountIds.Contains(account.Id));

    // True only on proof: the chat is refused and the embedding call works.
    private async Task<bool> OnlyVectorizesAsync(LlmProvider provider, CancellationToken cancellationToken) =>
        (await tester.TestAsync(provider, cancellationToken).ConfigureAwait(false)).IsRefusal
        && (await tester.TestEmbeddingAsync(provider, cancellationToken).ConfigureAwait(false)).Success;

    private async Task<AddProviderResult> SaveAsync(LlmProviderDraft normalized, LlmProvider provider, bool onlyVectorizes, CancellationToken cancellationToken)
    {
        await _lock.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            // Read again: the settings may have changed while the provider was asked.
            var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
            var errors = Validate(normalized, settings);
            if (errors.Count > 0)
            {
                return new AddProviderResult(null, errors, null);
            }

            settings.Add(provider, onlyVectorizes);
            await repository.SaveAsync(settings, cancellationToken).ConfigureAwait(false);
            return new AddProviderResult(Summarize(provider, settings), [], ConnectionTestResult.Ok());
        }
        finally
        {
            _lock.Release();
        }
    }

    private async Task<bool> ChangeAsync(Func<LlmSettings, bool> change, CancellationToken cancellationToken)
    {
        await _lock.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            var settings = await repository.LoadAsync(cancellationToken).ConfigureAwait(false);
            if (!change(settings))
            {
                return false;
            }

            await repository.SaveAsync(settings, cancellationToken).ConfigureAwait(false);
            return true;
        }
        finally
        {
            _lock.Release();
        }
    }

    private static bool TrySelect(Action select)
    {
        try
        {
            select();
            return true;
        }
        catch (ArgumentException)
        {
            return false;
        }
    }

    private static IReadOnlyList<FieldError> Validate(LlmProviderDraft normalized, LlmSettings settings, bool includeModel = true) =>
        settings.Accounts.Count >= LlmProviderLimits.MaxProviders || settings.Models.Count >= LlmProviderLimits.MaxModels
            ? [new FieldError(string.Empty, LlmProviderErrors.TooMany)]
            : LlmProviderValidator.Validate(normalized, settings.Accounts.Select(account => account.Name), includeModel);

    private static LlmProviderSummary Summarize(LlmProvider provider, LlmSettings settings)
    {
        var model = settings.Models.First(candidate => candidate.Id == provider.Id);
        return new LlmProviderSummary(
            provider.Id,
            provider.Name,
            provider.BaseUrl,
            provider.Model,
            HasKey: provider.ApiKey.Length > 0,
            KeyUnreadable: settings.UnreadableKeyProviderIds.Contains(provider.Id))
        {
            AccountId = model.AccountId,
            Label = model.Label,
            Kind = model.Kind,
            Context = model.Context,
            InputPrice = model.InputPrice,
            OutputPrice = model.OutputPrice,
        };
    }

    // The key is kept to forget a list asked with another one. Not a record: nothing of it is ever printed.
    private sealed class RememberedList(string apiKey, IReadOnlyList<CatalogModel> models, DateTimeOffset at)
    {
        public string ApiKey { get; } = apiKey;

        public IReadOnlyList<CatalogModel> Models { get; } = models;

        public DateTimeOffset At { get; } = at;
    }
}
