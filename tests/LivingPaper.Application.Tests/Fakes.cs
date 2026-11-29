using LivingPaper.Application;
using LivingPaper.Domain;

namespace LivingPaper.Application.Tests;

// A language model that answers with what the test says. Streaming is not used by the code under test.
internal sealed class FakeChatModel(Func<IReadOnlyList<ChatMessage>, CancellationToken, Task<string>> reply) : IChatModel
{
    public IAsyncEnumerable<string> StreamReplyAsync(IReadOnlyList<ChatMessage> messages, ChatUsageMeter? usage, CancellationToken cancellationToken) =>
        throw new NotSupportedException();

    public Task<string> CompleteAsync(IReadOnlyList<ChatMessage> messages, ChatUsageMeter? usage, CancellationToken cancellationToken) =>
        reply(messages, cancellationToken);
}

internal sealed class FakeChatModelFactory : IChatModelFactory
{
    public List<(LlmProvider Provider, bool Retry)> Created { get; } = [];

    public List<IReadOnlyList<ChatMessage>> Sent { get; } = [];

    public Func<IReadOnlyList<ChatMessage>, CancellationToken, Task<string>> Reply { get; set; } = (_, _) => Task.FromResult("pong");

    public Exception? CreateFailure { get; set; }

    public IChatModel Create(LlmProvider provider, bool retryPassingFailures = true)
    {
        if (CreateFailure is not null)
        {
            throw CreateFailure;
        }

        Created.Add((provider, retryPassingFailures));
        return new FakeChatModel((messages, cancellationToken) =>
        {
            Sent.Add(messages);
            return Reply(messages, cancellationToken);
        });
    }
}

internal sealed class FakePromptProvider(string text = "Reply with the single word: pong", Exception? failure = null) : IPromptProvider
{
    public List<(string Key, IReadOnlyDictionary<string, string> Variables)> Requests { get; } = [];

    public Task<string> RenderAsync(string key, IReadOnlyDictionary<string, string> variables, CancellationToken cancellationToken)
    {
        Requests.Add((key, variables));
        return failure is null ? Task.FromResult(text) : Task.FromException<string>(failure);
    }
}

// Keeps the settings like a file would: what is loaded is a copy, so a change only counts once it is saved.
internal sealed class InMemoryLlmSettingsRepository : ILlmSettingsRepository
{
    private LlmSettings _stored = new();

    public int Saves { get; private set; }

    public Exception? LoadFailure { get; set; }

    public Func<Task>? BeforeSave { get; set; }

    public Task<LlmSettings> LoadAsync(CancellationToken cancellationToken) =>
        LoadFailure is null ? Task.FromResult(Copy(_stored)) : Task.FromException<LlmSettings>(LoadFailure);

    public async Task SaveAsync(LlmSettings settings, CancellationToken cancellationToken)
    {
        if (BeforeSave is not null)
        {
            await BeforeSave();
        }

        _stored = Copy(settings);
        Saves++;
    }

    public void Seed(LlmSettings settings) => _stored = Copy(settings);

    private static LlmSettings Copy(LlmSettings settings) => LlmSettings.Restore(
        settings.Accounts, settings.Models, settings.AnalysisProviderId, settings.ChatProviderId, settings.EmbeddingProviderId, settings.UnreadableAccountIds);
}

internal sealed class FakeConnectionTester(
    Func<LlmProvider, Task<ConnectionTestResult>>? test = null,
    Func<LlmProvider, Task<ConnectionTestResult>>? embeddingTest = null) : ILlmConnectionTester
{
    // The models tried with a chat call.
    public List<LlmProvider> Tested { get; } = [];

    // The models tried with an embedding call.
    public List<LlmProvider> Embedded { get; } = [];

    public Task<ConnectionTestResult> TestAsync(LlmProvider provider, CancellationToken cancellationToken)
    {
        Tested.Add(provider);
        return test is null ? Task.FromResult(ConnectionTestResult.Ok()) : test(provider);
    }

    public Task<ConnectionTestResult> TestEmbeddingAsync(LlmProvider provider, CancellationToken cancellationToken)
    {
        Embedded.Add(provider);
        return embeddingTest is null ? Task.FromResult(ConnectionTestResult.Ok()) : embeddingTest(provider);
    }
}

// An embedding model that answers with what the test says.
internal sealed class FakeEmbeddingModelFactory : IEmbeddingModelFactory
{
    public List<(LlmProvider Provider, bool Retry)> Created { get; } = [];

    public List<IReadOnlyList<string>> Sent { get; } = [];

    public Func<IReadOnlyList<string>, CancellationToken, Task<IReadOnlyList<float[]>>> Reply { get; set; } =
        (texts, _) => Task.FromResult<IReadOnlyList<float[]>>([.. texts.Select(text => new float[] { text.Length, 1f })]);

    public Exception? CreateFailure { get; set; }

    // What a successful call reports.
    public int TokensPerText { get; set; }

    public IEmbeddingModel Create(LlmProvider provider, bool retryPassingFailures = true)
    {
        if (CreateFailure is not null)
        {
            throw CreateFailure;
        }

        Created.Add((provider, retryPassingFailures));
        return new Model(this);
    }

    private sealed class Model(FakeEmbeddingModelFactory owner) : IEmbeddingModel
    {
        public async Task<IReadOnlyList<float[]>> EmbedAsync(IReadOnlyList<string> texts, ChatUsageMeter? usage, CancellationToken cancellationToken)
        {
            owner.Sent.Add(texts);
            var vectors = await owner.Reply(texts, cancellationToken);
            usage?.Add(owner.TokensPerText * texts.Count, 0, 0);
            return vectors;
        }
    }
}

internal sealed class FakeModelCatalog(Func<string, string, ModelListResult>? list = null) : IModelCatalog
{
    public List<(string BaseUrl, string ApiKey)> Asked { get; } = [];

    public Task<ModelListResult> ListAsync(string baseUrl, string apiKey, CancellationToken cancellationToken)
    {
        Asked.Add((baseUrl, apiKey));
        return Task.FromResult(list is null ? ModelListResult.Found(["gpt-5-nano", "gpt-5", "gpt-4o"]) : list(baseUrl, apiKey));
    }
}
