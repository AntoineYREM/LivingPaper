using System.Text;
using System.Text.Json;
using LivingPaper.Application;
using LivingPaper.Domain;
using Shouldly;

namespace LivingPaper.Persistence.Tests;

// PAPER-109: settings.json now holds providers and the models kept from them (schemaVersion 2). A file of version 1, where
// each model carried its own address and key, is converted, and a copy of it is made before it is replaced.
public sealed class LlmSettingsMigrationTests : IDisposable
{
    private const string Key = "sk-this-is-the-secret-key";
    private const string OtherKey = "sk-this-is-the-other-key";
    private const string IdA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    private const string IdB = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
    private const string IdC = "cccccccccccccccccccccccccccccccc";
    private const string Router = "https://openrouter.ai/api/v1";

    private readonly TempDirectory _temp = new();
    private readonly Protector _protector = new();
    private readonly JsonLlmSettingsRepository _repository;

    public LlmSettingsMigrationTests()
    {
        Directory.CreateDirectory(_temp.Path);
        _repository = new JsonLlmSettingsRepository(_temp.Path, _protector);
    }

    public void Dispose() => _temp.Dispose();

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private string Current => Path.Combine(_temp.Path, "settings.json");

    private string Backup => Path.Combine(_temp.Path, "settings.v1.json");

    private string Entry(string id, string name, string baseUrl, string model, string? key) =>
        $$"""{ "id": "{{id}}", "name": "{{name}}", "baseUrl": "{{baseUrl}}", "model": "{{model}}"{{(key is null ? string.Empty : $", \"protectedApiKey\": \"{(key.StartsWith("lost:", StringComparison.Ordinal) ? key : _protector.Protect(key))}\"")}} }""";

    private Task WriteV1Async(string choices, params string[] entries) =>
        File.WriteAllTextAsync(Current, $$"""{ "schemaVersion": 1, "providers": [{{string.Join(", ", entries)}}]{{choices}} }""", Token);

    [Fact]
    public async Task ModelsWithTheSameAddressAndKey_ComeUnderOneProvider_AndTheChoicesAreKept()
    {
        await WriteV1Async(
            $""", "analysisProviderId": "{IdA}", "chatProviderId": "{IdB}" """,
            Entry(IdA, "My reader", Router, "deepseek/deepseek-v4.1-flash", Key),
            Entry(IdB, "My talker", Router + "/", "openai/gpt-5-mini", Key));

        var settings = await _repository.LoadAsync(Token);

        var account = settings.Accounts.ShouldHaveSingleItem();
        (account.Name, account.BaseUrl, account.ApiKey).ShouldBe(("OpenRouter", Router, Key));
        settings.Models.Select(model => (model.Id, model.AccountId, model.Model)).ShouldBe(
            [(IdA, account.Id, "deepseek/deepseek-v4.1-flash"), (IdB, account.Id, "openai/gpt-5-mini")]);
        settings.AnalysisProvider!.Model.ShouldBe("deepseek/deepseek-v4.1-flash");
        settings.ChatProvider!.Model.ShouldBe("openai/gpt-5-mini");
        settings.ChatProvider.ApiKey.ShouldBe(Key);
    }

    [Fact]
    public async Task ModelsWithDifferentKeys_StayUnderDifferentProviders_WithDifferentNames()
    {
        await WriteV1Async(string.Empty, Entry(IdA, "One", Router, "a", Key), Entry(IdB, "Two", Router, "b", OtherKey));

        var settings = await _repository.LoadAsync(Token);

        settings.Accounts.Select(account => (account.Name, account.ApiKey)).ShouldBe([("OpenRouter", Key), ("OpenRouter 2", OtherKey)]);
    }

    [Fact]
    public async Task AProviderThatIsNotAKnownOne_KeepsTheNameOfItsFirstModel()
    {
        await WriteV1Async(string.Empty, Entry(IdA, "My server", "http://localhost:1234/v1", "a", null), Entry(IdB, "Other", "http://localhost:1234/v1", "b", null));

        var settings = await _repository.LoadAsync(Token);

        settings.Accounts.ShouldHaveSingleItem().Name.ShouldBe("My server");
        settings.Models.Count.ShouldBe(2);
    }

    // A known name taken by a server of the user: the second one gets a number.
    [Fact]
    public async Task TwoProvidersNeverGetTheSameName()
    {
        await WriteV1Async(string.Empty, Entry(IdA, "OpenRouter", "http://localhost:1234/v1", "a", null), Entry(IdB, "Router", Router, "b", Key));

        var settings = await _repository.LoadAsync(Token);

        settings.Accounts.Select(account => account.Name).ShouldBe(["OpenRouter", "OpenRouter 2"]);
    }

    [Fact]
    public async Task TheModelChosenForVectorizationAlone_IsKnownAsAnEmbeddingModel()
    {
        await WriteV1Async(
            $""", "chatProviderId": "{IdA}", "embeddingProviderId": "{IdB}" """,
            Entry(IdA, "Talker", Router, "a", Key), Entry(IdB, "Vectors", Router, "bge", Key));

        var settings = await _repository.LoadAsync(Token);

        settings.Models.Single(model => model.Id == IdB).Kind.ShouldBe(ModelKind.Embedding);
        settings.Models.Single(model => model.Id == IdA).Kind.ShouldBe(ModelKind.Unknown);
        settings.EmbeddingProviderId.ShouldBe(IdB);
    }

    [Fact]
    public async Task ReadingAFileOfVersion1_ChangesNothingOnDisk_AndAlwaysGivesTheSameIds()
    {
        await WriteV1Async(string.Empty, Entry(IdA, "One", Router, "a", Key), Entry(IdB, "Two", Router, "b", Key));
        var before = await File.ReadAllBytesAsync(Current, Token);

        var first = await _repository.LoadAsync(Token);
        var second = await _repository.LoadAsync(Token);

        second.Accounts.Select(account => account.Id).ShouldBe(first.Accounts.Select(account => account.Id));
        (await File.ReadAllBytesAsync(Current, Token)).ShouldBe(before);
        File.Exists(Backup).ShouldBeFalse();
    }

    [Fact]
    public async Task TheFirstSave_CopiesTheOldFile_ThenWritesVersion2()
    {
        await WriteV1Async($""", "chatProviderId": "{IdA}" """, Entry(IdA, "One", Router, "a", Key), Entry(IdB, "Two", Router, "b", Key));
        var before = await File.ReadAllBytesAsync(Current, Token);

        await _repository.SaveAsync(await _repository.LoadAsync(Token), Token);

        (await File.ReadAllBytesAsync(Backup, Token)).ShouldBe(before);
        var text = await File.ReadAllTextAsync(Current, Token);
        text.ShouldNotContain(Key);
        using var json = JsonDocument.Parse(text);
        json.RootElement.GetProperty("schemaVersion").GetInt32().ShouldBe(2);
        json.RootElement.GetProperty("providers").GetArrayLength().ShouldBe(1);
        json.RootElement.GetProperty("models").GetArrayLength().ShouldBe(2);
        var reloaded = await _repository.LoadAsync(Token);
        reloaded.ChatProvider!.ApiKey.ShouldBe(Key);
        reloaded.ChatProviderId.ShouldBe(IdA);
    }

    // A key the user deleted or replaced must not stay on disk in the copy.
    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task TheCopy_IsDeleted_OnceItHoldsAKeyTheUserNoLongerHas(bool deleted)
    {
        await WriteV1Async(string.Empty, Entry(IdA, "One", Router, "a", Key), Entry(IdB, "Two", "http://localhost:1/v1", "b", OtherKey));
        await _repository.SaveAsync(await _repository.LoadAsync(Token), Token);
        File.Exists(Backup).ShouldBeTrue();
        var settings = await _repository.LoadAsync(Token);

        if (deleted)
        {
            settings.RemoveAccount(settings.Accounts[1].Id);
        }
        else
        {
            settings.ReplaceKey(settings.Accounts[0].Id, "sk-a-new-key");
        }

        await _repository.SaveAsync(settings, Token);

        File.Exists(Backup).ShouldBeFalse();
    }

    [Fact]
    public async Task TheCopy_Stays_WhileEveryKeyOfItIsStillHeld()
    {
        await WriteV1Async(string.Empty, Entry(IdA, "One", Router, "a", Key));
        await _repository.SaveAsync(await _repository.LoadAsync(Token), Token);
        var settings = await _repository.LoadAsync(Token);

        settings.RemoveModel(IdA);
        await _repository.SaveAsync(settings, Token);

        File.Exists(Backup).ShouldBeTrue();
    }

    [Fact]
    public async Task KeysThatCannotBeRead_AreKeptAsTheyWere()
    {
        await WriteV1Async(string.Empty, Entry(IdA, "Lost", Router, "a", "lost:abc"), Entry(IdB, "Lost too", Router, "b", "lost:abc"));

        var settings = await _repository.LoadAsync(Token);
        settings.Accounts.Count.ShouldBe(1);
        settings.UnreadableKeyProviderIds.ShouldBe([IdA, IdB]);
        await _repository.SaveAsync(settings, Token);

        (await File.ReadAllTextAsync(Current, Token)).ShouldContain("lost:abc");
        (await _repository.LoadAsync(Token)).UnreadableAccountIds.Count.ShouldBe(1);
        File.Exists(Backup).ShouldBeTrue();
    }

    // ---- Version 2 ----

    [Fact]
    public async Task SaveThenLoad_GivesBackWhatTheProviderSaidOfAModel()
    {
        var settings = new LlmSettings();
        settings.AddAccount(new ProviderAccount(IdA, "OpenRouter", Router, Key));
        var model = new KeptModel(IdB, IdA, "baai/bge-m3") { Label = "BAAI: bge-m3", Kind = ModelKind.Embedding, Context = 8_194, InputPrice = 0.01m, OutputPrice = 0m };
        settings.Keep(model);
        settings.AddAccount(new ProviderAccount(IdC, "Empty", "http://localhost:1/v1", string.Empty));

        await _repository.SaveAsync(settings, Token);
        var loaded = await _repository.LoadAsync(Token);

        loaded.Models.ShouldBe([model]);
        loaded.Accounts.ShouldBe(settings.Accounts);
        loaded.EmbeddingProviderId.ShouldBe(IdB);
        File.Exists(Backup).ShouldBeFalse();
    }

    private static string V2(string models) =>
        $$"""{ "schemaVersion": 2, "providers": [ { "id": "{{IdA}}", "name": "P", "baseUrl": "https://example.com/v1" } ], "models": [ {{models}} ] }""";

    [Theory]
    [InlineData($$"""{ "id": "{{IdB}}", "providerId": "{{IdC}}", "model": "m" }""")]
    [InlineData($$"""{ "id": "nope", "providerId": "{{IdA}}", "model": "m" }""")]
    [InlineData($$"""{ "id": "{{IdB}}", "providerId": "{{IdA}}" }""")]
    [InlineData($$"""{ "id": "{{IdB}}", "providerId": "{{IdA}}", "model": "m", "kind": "video" }""")]
    [InlineData($$"""{ "id": "{{IdB}}", "providerId": "{{IdA}}", "model": "m", "context": -1 }""")]
    [InlineData($$"""{ "id": "{{IdB}}", "providerId": "{{IdA}}", "model": "m", "inputPrice": -1 }""")]
    [InlineData("null")]
    public async Task AModelThatBreaksTheRules_IsAClearError(string model)
    {
        await File.WriteAllTextAsync(Current, V2(model), Token);

        await Should.ThrowAsync<SettingsFileException>(() => _repository.LoadAsync(Token));
    }

    private sealed class Protector : ISecretProtector
    {
        public string Protect(string secret) => "enc:" + Convert.ToBase64String(Encoding.UTF8.GetBytes(secret));

        public bool TryUnprotect(string protectedText, out string secret)
        {
            var mine = protectedText.StartsWith("enc:", StringComparison.Ordinal);
            secret = mine ? Encoding.UTF8.GetString(Convert.FromBase64String(protectedText[4..])) : string.Empty;
            return mine;
        }
    }
}
