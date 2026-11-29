namespace LivingPaper.Domain;

// The user's providers, the models kept from them, and which model is used for analyzing books, which one for chatting and,
// optionally, which one turns text into vectors (embeddings, to find passages of a book). Analysis and chat can share a
// model or use different ones (a cheap one to read books, a better one to chat).
// A kept model with the address and key of its provider is an LlmProvider: what the application calls. The ids of the three
// uses are those of kept models.
public sealed class LlmSettings
{
    private readonly List<ProviderAccount> _accounts = [];
    private readonly List<KeptModel> _models = [];
    private readonly HashSet<string> _unreadableAccountIds = new(StringComparer.Ordinal);

    public IReadOnlyList<ProviderAccount> Accounts => _accounts.AsReadOnly();

    public IReadOnlyList<KeptModel> Models => _models.AsReadOnly();

    // Every kept model as the application calls it.
    public IReadOnlyList<LlmProvider> Providers => _models.Select(Callable).ToList().AsReadOnly();

    public string? AnalysisProviderId { get; private set; }

    public string? ChatProviderId { get; private set; }

    // null (the default): no passages of the books are looked for.
    public string? EmbeddingProviderId { get; private set; }

    // Providers whose key was stored but cannot be decrypted any more (the encryption keys of the application were lost, for
    // instance a volume restored without them). They have an empty key and their models cannot be used until it is replaced.
    public IReadOnlyCollection<string> UnreadableAccountIds => _unreadableAccountIds;

    // The models of those providers.
    public IReadOnlyCollection<string> UnreadableKeyProviderIds =>
        _models.Where(model => _unreadableAccountIds.Contains(model.AccountId)).Select(model => model.Id).ToList();

    public LlmProvider? AnalysisProvider => Find(AnalysisProviderId);

    public LlmProvider? ChatProvider => Find(ChatProviderId);

    public LlmProvider? EmbeddingProvider => Find(EmbeddingProviderId);

    // Each use is disabled until a usable model is chosen, for instance after the chosen one was deleted.
    public bool IsAnalysisEnabled => IsUsable(AnalysisProviderId);

    public bool IsChatEnabled => IsUsable(ChatProviderId);

    public bool IsEmbeddingEnabled => IsUsable(EmbeddingProviderId);

    // A use with no model: the next model kept fills it, if it can do it.
    public bool HasEmptyChoice => AnalysisProviderId is null || ChatProviderId is null || EmbeddingProviderId is null;

    // Rebuilds the settings from storage. Nothing is selected by itself; a selection of a model that does not exist is
    // dropped. Throws ArgumentException when two providers share an id or a name, when two models share an id, when a model
    // has no provider, or when there are too many.
    public static LlmSettings Restore(
        IEnumerable<ProviderAccount> accounts,
        IEnumerable<KeptModel> models,
        string? analysisModelId,
        string? chatModelId,
        string? embeddingModelId,
        IEnumerable<string>? unreadableAccountIds = null)
    {
        ArgumentNullException.ThrowIfNull(accounts);
        ArgumentNullException.ThrowIfNull(models);
        var settings = new LlmSettings();
        try
        {
            foreach (var account in accounts)
            {
                settings.AddAccount(account);
            }

            foreach (var model in models)
            {
                settings.Keep(model, fill: false);
            }
        }
        catch (InvalidOperationException exception)
        {
            throw new ArgumentException(exception.Message, nameof(accounts));
        }

        settings.AnalysisProviderId = settings.FindModel(analysisModelId)?.Id;
        settings.ChatProviderId = settings.FindModel(chatModelId)?.Id;
        settings.EmbeddingProviderId = settings.FindModel(embeddingModelId)?.Id;
        foreach (var id in unreadableAccountIds ?? [])
        {
            if (settings.FindAccount(id) is not null)
            {
                settings._unreadableAccountIds.Add(id);
            }
        }

        return settings;
    }

    // The same from models that each carry their own address and key: each one is a provider with one model, under the same
    // id. unreadableKeyProviderIds are those whose key cannot be read.
    public static LlmSettings Restore(
        IEnumerable<LlmProvider> providers,
        string? analysisProviderId,
        string? chatProviderId,
        IEnumerable<string>? unreadableKeyProviderIds = null,
        string? embeddingProviderId = null)
    {
        ArgumentNullException.ThrowIfNull(providers);
        var list = providers.ToList();
        return Restore(
            list.Select(AccountOf),
            list.Select(provider => new KeptModel(provider.Id, provider.Id, provider.Model)),
            analysisProviderId,
            chatProviderId,
            embeddingProviderId,
            unreadableKeyProviderIds);
    }

    // Throws InvalidOperationException when the id or the name is already used, or there are too many providers: the caller
    // checks with the validator first.
    public void AddAccount(ProviderAccount account)
    {
        ArgumentNullException.ThrowIfNull(account);
        if (_accounts.Count >= LlmProviderLimits.MaxProviders)
        {
            throw new InvalidOperationException($"There cannot be more than {LlmProviderLimits.MaxProviders} providers.");
        }

        if (FindAccount(account.Id) is not null)
        {
            throw new InvalidOperationException("Two providers have the same id.");
        }

        if (_accounts.Any(existing => string.Equals(existing.Name.Trim(), account.Name.Trim(), StringComparison.OrdinalIgnoreCase)))
        {
            throw new InvalidOperationException("Two providers have the same name.");
        }

        _accounts.Add(account);
    }

    // Keeps a model of a provider. fill: it is chosen at once for the uses that have none and that it fits, so the
    // application is usable; an embedding model fills vectorization alone, and a model of unknown kind is taken for one that
    // chats. A choice already made is never replaced.
    public void Keep(KeptModel model, bool fill = true)
    {
        ArgumentNullException.ThrowIfNull(model);
        if (FindAccount(model.AccountId) is null)
        {
            throw new InvalidOperationException("A model has no provider.");
        }

        if (_models.Count >= LlmProviderLimits.MaxModels)
        {
            throw new InvalidOperationException($"There cannot be more than {LlmProviderLimits.MaxModels} models.");
        }

        if (FindModel(model.Id) is not null)
        {
            throw new InvalidOperationException("Two models have the same id.");
        }

        if (_models.Any(existing => existing.AccountId == model.AccountId && existing.Model == model.Model))
        {
            throw new InvalidOperationException("This model is already kept.");
        }

        _models.Add(model);
        if (!fill)
        {
            return;
        }

        if (model.Kind == ModelKind.Embedding)
        {
            if (ModelRequirements.Fits(model, ModelUse.Embedding))
            {
                EmbeddingProviderId ??= model.Id;
            }

            return;
        }

        if (ModelRequirements.Fits(model, ModelUse.Analysis))
        {
            AnalysisProviderId ??= model.Id;
        }

        if (ModelRequirements.Fits(model, ModelUse.Chat))
        {
            ChatProviderId ??= model.Id;
        }
    }

    // A provider with one model, under the same id. onlyVectorizes: the model fills vectorization alone.
    public void Add(LlmProvider provider, bool onlyVectorizes = false)
    {
        ArgumentNullException.ThrowIfNull(provider);
        if (FindModel(provider.Id) is not null || _models.Count >= LlmProviderLimits.MaxModels)
        {
            throw new InvalidOperationException("A language model with this id already exists, or there are too many.");
        }

        AddAccount(AccountOf(provider));
        Keep(new KeptModel(provider.Id, provider.Id, provider.Model) { Kind = onlyVectorizes ? ModelKind.Embedding : ModelKind.Unknown });
    }

    // A removed model that was chosen is unchosen. Nothing is chosen in its place: the user picks another one, or the next
    // model kept fills it. Its provider stays.
    public bool RemoveModel(string id)
    {
        if (FindModel(id) is not { } model)
        {
            return false;
        }

        _models.Remove(model);
        if (AnalysisProviderId == id)
        {
            AnalysisProviderId = null;
        }

        if (ChatProviderId == id)
        {
            ChatProviderId = null;
        }

        if (EmbeddingProviderId == id)
        {
            EmbeddingProviderId = null;
        }

        return true;
    }

    // The provider, its key and its models.
    public bool RemoveAccount(string id)
    {
        if (FindAccount(id) is not { } account)
        {
            return false;
        }

        foreach (var model in _models.Where(model => model.AccountId == id).ToList())
        {
            RemoveModel(model.Id);
        }

        _accounts.Remove(account);
        _unreadableAccountIds.Remove(id);
        return true;
    }

    public bool ReplaceKey(string accountId, string apiKey)
    {
        ArgumentNullException.ThrowIfNull(apiKey);
        var index = _accounts.FindIndex(account => account.Id == accountId);
        if (index < 0)
        {
            return false;
        }

        _accounts[index] = _accounts[index] with { ApiKey = apiKey };
        _unreadableAccountIds.Remove(accountId);
        return true;
    }

    // null: no model, which disables that use. Throws ArgumentException for a model that does not exist.
    public void SelectForAnalysis(string? id) => AnalysisProviderId = ResolveSelection(id);

    public void SelectForChat(string? id) => ChatProviderId = ResolveSelection(id);

    public void SelectForEmbedding(string? id) => EmbeddingProviderId = ResolveSelection(id);

    private string? ResolveSelection(string? id)
    {
        if (id is null)
        {
            return null;
        }

        return FindModel(id)?.Id ?? throw new ArgumentException("There is no such language model.", nameof(id));
    }

    private static ProviderAccount AccountOf(LlmProvider provider) => new(provider.Id, provider.Name, provider.BaseUrl, provider.ApiKey);

    private LlmProvider Callable(KeptModel model)
    {
        var account = FindAccount(model.AccountId)!;
        return new LlmProvider(model.Id, account.Name, account.BaseUrl, account.ApiKey, model.Model);
    }

    private ProviderAccount? FindAccount(string? id) => id is null ? null : _accounts.Find(account => account.Id == id);

    private KeptModel? FindModel(string? id) => id is null ? null : _models.Find(model => model.Id == id);

    private LlmProvider? Find(string? id) => FindModel(id) is { } model ? Callable(model) : null;

    private bool IsUsable(string? id) => FindModel(id) is { } model && !_unreadableAccountIds.Contains(model.AccountId);
}
