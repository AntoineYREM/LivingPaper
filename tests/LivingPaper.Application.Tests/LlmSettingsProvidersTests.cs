using LivingPaper.Application;
using LivingPaper.Domain;
using Shouldly;

namespace LivingPaper.Application.Tests;

// PAPER-112 and PAPER-111: connecting a provider, keeping models from its list, choosing what each one does, replacing a
// key and deleting a provider.
public sealed class LlmSettingsProvidersTests : IDisposable
{
    private const string Key = "sk-very-secret-key";
    private const string Router = "https://openrouter.ai/api/v1";

    private static readonly CatalogModel Big = new("vendor/big") { Label = "Vendor: Big", Kind = ModelKind.Chat, Context = 128_000, InputPrice = 1m, OutputPrice = 2m };
    private static readonly CatalogModel Small = new("vendor/small") { Kind = ModelKind.Chat, Context = 16_000 };
    private static readonly CatalogModel Vectors = new("baai/bge-m3") { Kind = ModelKind.Embedding, Context = 8_194 };
    private static readonly CatalogModel Plain = new("gpt-5");

    private readonly InMemoryLlmSettingsRepository _repository = new();
    private readonly ManualTimeProvider _clock = new(new DateTimeOffset(2026, 11, 29, 10, 0, 0, TimeSpan.Zero));
    private readonly List<LlmSettingsService> _services = [];

    private FakeConnectionTester _tester = new();
    private ModelListResult _list = ModelListResult.Found([Big, Small, Vectors, Plain]);
    private FakeModelCatalog? _catalog;
    private LlmSettingsService? _current;

    private LlmSettingsService Service => _current ??= NewService();

    public void Dispose() => _services.ForEach(service => service.Dispose());

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private LlmSettingsService NewService()
    {
        _catalog = new FakeModelCatalog((_, _) => _list);
        var service = new LlmSettingsService(_repository, _tester, _catalog, new PendingProviderStore(_clock), _clock);
        _services.Add(service);
        return service;
    }

    private static LlmProviderDraft Draft(string name = "OpenRouter", string key = Key, string url = Router) => new(name, url, key, null);

    private async Task<string> ConnectAsync(string name = "OpenRouter") =>
        (await Service.ConnectAsync(Draft(name), Token)).Provider.ShouldNotBeNull().Id;

    private async Task<LlmSettings> StoredAsync() => await _repository.LoadAsync(Token);

    // ---- Connecting ----

    [Fact]
    public async Task Connect_AsksForTheList_ThenSavesTheProviderWithNoModel()
    {
        var result = await Service.ConnectAsync(Draft(), Token);

        result.Succeeded.ShouldBeTrue();
        result.Provider!.Name.ShouldBe("OpenRouter");
        result.Provider.HasKey.ShouldBeTrue();
        result.ToString().ShouldNotContain(Key);
        var settings = await StoredAsync();
        settings.Accounts.ShouldHaveSingleItem().ApiKey.ShouldBe(Key);
        settings.Models.ShouldBeEmpty();
        _tester.Tested.ShouldBeEmpty(); // The list is the proof that the key works.
    }

    [Theory]
    [InlineData(ConnectionFailure.KeyRefused, 401)]
    [InlineData(ConnectionFailure.Unreachable, null)]
    [InlineData(ConnectionFailure.ProviderError, 503)]
    public async Task Connect_SavesNothing_WhenTheProviderDoesNotAccept(ConnectionFailure failure, int? status)
    {
        _list = ModelListResult.Failed(failure, status);

        var result = await Service.ConnectAsync(Draft(), Token);

        result.Succeeded.ShouldBeFalse();
        (result.Failure, result.HttpStatus).ShouldBe((failure, status));
        _repository.Saves.ShouldBe(0);
    }

    [Fact]
    public async Task Connect_SavesAProviderThatHasNoList()
    {
        _list = ModelListResult.Failed(ConnectionFailure.NoModelList, 404);

        (await Service.ConnectAsync(Draft(), Token)).Succeeded.ShouldBeTrue();

        (await StoredAsync()).Accounts.Count.ShouldBe(1);
    }

    [Fact]
    public async Task Connect_RefusesAWrongField_OrATakenName_WithoutAskingTheProvider()
    {
        await ConnectAsync();

        var result = await Service.ConnectAsync(new LlmProviderDraft("openrouter", "ftp://x", Key, null), Token);

        result.Errors.Select(error => (error.Field, error.Code)).ShouldBe([("name", "taken"), ("baseUrl", "scheme")]);
        _catalog!.Asked.Count.ShouldBe(1);
    }

    // ---- The list ----

    [Fact]
    public async Task TheList_IsAskedOnce_ThenRemembered_UntilItIsOldOrAskedAgain()
    {
        var id = await ConnectAsync();

        var first = (await Service.GetModelsAsync(id, refresh: false, Token)).ShouldNotBeNull();
        await Service.GetModelsAsync(id, refresh: false, Token);
        _catalog!.Asked.Count.ShouldBe(1);

        await Service.GetModelsAsync(id, refresh: true, Token);
        _catalog.Asked.Count.ShouldBe(2);
        _clock.Advance(LlmSettingsService.ListLifetime + TimeSpan.FromSeconds(1));
        await Service.GetModelsAsync(id, refresh: false, Token);
        _catalog.Asked.Count.ShouldBe(3);

        first.Models.ShouldBe([Big, Small, Vectors, Plain]);
        first.Provider.Id.ShouldBe(id);
        (await Service.GetModelsAsync("gone", refresh: false, Token)).ShouldBeNull();
    }

    [Fact]
    public async Task AFailedList_IsNotRemembered()
    {
        var id = await ConnectAsync();
        _list = ModelListResult.Failed(ConnectionFailure.Unreachable);

        var failed = await Service.GetModelsAsync(id, refresh: true, Token);
        _list = ModelListResult.Found([Big]);
        var next = await Service.GetModelsAsync(id, refresh: false, Token);

        failed!.Failure.ShouldBe(ConnectionFailure.Unreachable);
        next!.Models.ShouldBe([Big]);
    }

    // ---- Keeping ----

    [Fact]
    public async Task Keep_SavesWhatTheProviderSaid_AndFillsTheEmptyUses_WithNoTest()
    {
        var id = await ConnectAsync();

        var result = (await Service.KeepAsync(id, "vendor/big", Token)).ShouldNotBeNull();

        result.Succeeded.ShouldBeTrue();
        var model = (await StoredAsync()).Models.ShouldHaveSingleItem();
        (model.Model, model.Label, model.Kind, model.Context, model.InputPrice).ShouldBe(("vendor/big", "Vendor: Big", ModelKind.Chat, 128_000, 1m));
        var view = await Service.GetAsync(Token);
        view.AnalysisProviderId.ShouldBe(model.Id);
        view.ChatProviderId.ShouldBe(model.Id);
        _tester.Tested.ShouldBeEmpty();
        _tester.Embedded.ShouldBeEmpty();
    }

    [Fact]
    public async Task Keep_TwiceTheSameModel_ChangesNothing()
    {
        var id = await ConnectAsync();
        await Service.KeepAsync(id, "vendor/big", Token);
        var saves = _repository.Saves;

        (await Service.KeepAsync(id, "vendor/big", Token))!.Succeeded.ShouldBeTrue();

        _repository.Saves.ShouldBe(saves);
    }

    [Fact]
    public async Task Keep_RefusesAModelThatIsNotInTheList()
    {
        var id = await ConnectAsync();

        var result = await Service.KeepAsync(id, "vendor/gone", Token);

        result!.Errors.ShouldHaveSingleItem().Code.ShouldBe(LlmProviderErrors.NotInList);
        (await Service.KeepAsync("gone", "vendor/big", Token)).ShouldBeNull();
    }

    [Fact]
    public async Task Keep_TriesAnEmbeddingModel_BeforeItFillsVectorization()
    {
        var id = await ConnectAsync();

        await Service.KeepAsync(id, "baai/bge-m3", Token);

        _tester.Embedded.ShouldHaveSingleItem().Model.ShouldBe("baai/bge-m3");
        (await Service.GetAsync(Token)).EmbeddingProviderId.ShouldNotBeNull();
    }

    [Fact]
    public async Task Keep_AnEmbeddingModelThatFailsItsTry_IsKept_ButChosenForNothing()
    {
        _tester = new FakeConnectionTester(embeddingTest: _ => Task.FromResult(ConnectionTestResult.Failed(ConnectionFailure.ProviderError, 503)));
        var id = await ConnectAsync();

        var result = await Service.KeepAsync(id, "baai/bge-m3", Token);

        result!.Succeeded.ShouldBeTrue();
        result.Connection.ShouldNotBeNull().Success.ShouldBeFalse(); // The page says why it was not chosen.
        (await StoredAsync()).Models.Count.ShouldBe(1);
        (await Service.GetAsync(Token)).EmbeddingProviderId.ShouldBeNull();
    }

    // A list of names only: the model is tried, to know whether it chats or only vectorizes (as before 0.8.0).
    [Fact]
    public async Task Keep_AModelOfUnknownKind_ThatOnlyVectorizes_FillsVectorizationAlone()
    {
        _tester = new FakeConnectionTester(test: _ => Task.FromResult(ConnectionTestResult.Failed(ConnectionFailure.ProviderError, 400)));
        var id = await ConnectAsync();

        await Service.KeepAsync(id, "gpt-5", Token);

        var view = await Service.GetAsync(Token);
        view.EmbeddingProviderId.ShouldNotBeNull();
        view.ChatProviderId.ShouldBeNull();
        (await StoredAsync()).Models[0].Kind.ShouldBe(ModelKind.Embedding);
    }

    [Fact]
    public async Task KeepTyped_TestsTheModel_ForAProviderWithNoList()
    {
        _list = ModelListResult.Failed(ConnectionFailure.NoModelList, 404);
        var id = await ConnectAsync();

        var result = await Service.KeepTypedAsync(id, "  llama3  ", Token);

        result!.Succeeded.ShouldBeTrue();
        _tester.Tested.ShouldHaveSingleItem().Model.ShouldBe("llama3");
        (await Service.GetAsync(Token)).ChatProviderId.ShouldNotBeNull();
    }

    [Fact]
    public async Task KeepTyped_KeepsNothing_WhenTheModelAnswersNoCall_OrTheFieldIsEmpty()
    {
        var refusal = Task.FromResult(ConnectionTestResult.Failed(ConnectionFailure.ModelUnknown, 404));
        _tester = new FakeConnectionTester(_ => refusal, _ => refusal);
        _list = ModelListResult.Failed(ConnectionFailure.NoModelList, 404);
        var id = await ConnectAsync();

        (await Service.KeepTypedAsync(id, "nope", Token))!.Connection!.Success.ShouldBeFalse();
        (await Service.KeepTypedAsync(id, " ", Token))!.Errors.ShouldHaveSingleItem().Code.ShouldBe(LlmProviderErrors.Required);
        (await StoredAsync()).Models.ShouldBeEmpty();
    }

    // A provider with a list offers the models of its list only.
    [Fact]
    public async Task KeepTyped_IsRefused_ForAProviderThatHasAList()
    {
        var id = await ConnectAsync();

        var result = await Service.KeepTypedAsync(id, "anything", Token);

        result!.Errors.ShouldHaveSingleItem().Code.ShouldBe(LlmProviderErrors.NotInList);
        _tester.Tested.ShouldBeEmpty();
    }

    // ---- Choosing ----

    [Fact]
    public async Task AModelTooSmallForAUse_CannotBeChosenForIt()
    {
        var id = await ConnectAsync();
        await Service.KeepAsync(id, "vendor/big", Token);
        var small = (await Service.KeepAsync(id, "vendor/small", Token))!.Kept!.Id;

        (await Service.SelectForAnalysisAsync(small, Token)).ShouldBeFalse();
        (await Service.SelectForChatAsync(small, Token)).ShouldBeTrue();
        (await Service.SelectForEmbeddingAsync(small, Token)).ShouldBeNull();
    }

    [Fact]
    public async Task AChoiceMadeBefore_StaysAllowed_EvenWhenItsModelIsBelowTheMinimum()
    {
        var settings = new LlmSettings();
        settings.AddAccount(new ProviderAccount("p", "Old", Router, Key));
        settings.Keep(new KeptModel("m", "p", "vendor/small") { Context = 4_000 }, fill: false);
        settings.SelectForAnalysis("m");
        _repository.Seed(settings);

        (await Service.SelectForAnalysisAsync("m", Token)).ShouldBeTrue();
    }

    // ---- Removing, replacing a key ----

    [Fact]
    public async Task Drop_RemovesAModel_AndKeepsItsProvider()
    {
        var id = await ConnectAsync();
        var model = (await Service.KeepAsync(id, "vendor/big", Token))!.Kept!.Id;

        (await Service.DropAsync(model, Token)).ShouldBeTrue();

        (await StoredAsync()).Accounts.Count.ShouldBe(1);
        (await Service.GetAsync(Token)).ChatProviderId.ShouldBeNull();
        (await Service.DropAsync(model, Token)).ShouldBeFalse();
    }

    [Fact]
    public async Task DeleteProvider_RemovesItsKeyAndItsModels()
    {
        var id = await ConnectAsync();
        await Service.KeepAsync(id, "vendor/big", Token);

        (await Service.DeleteProviderAsync(id, Token)).ShouldBeTrue();

        var settings = await StoredAsync();
        settings.Accounts.ShouldBeEmpty();
        settings.Models.ShouldBeEmpty();
        (await Service.DeleteProviderAsync(id, Token)).ShouldBeFalse();
    }

    [Fact]
    public async Task ReplaceKey_ChecksTheNewKey_ThenSavesIt_AndKeepsTheModels()
    {
        var id = await ConnectAsync();
        await Service.KeepAsync(id, "vendor/big", Token);

        var result = (await Service.ReplaceKeyAsync(id, "  sk-new-key  ", Token)).ShouldNotBeNull();

        result.Succeeded.ShouldBeTrue();
        var settings = await StoredAsync();
        settings.Accounts[0].ApiKey.ShouldBe("sk-new-key");
        settings.Models.Count.ShouldBe(1);
        _catalog!.Asked[^1].ApiKey.ShouldBe("sk-new-key");
    }

    [Theory]
    [InlineData(ConnectionFailure.KeyRefused, 401)]
    [InlineData(ConnectionFailure.Unreachable, null)]
    public async Task ReplaceKey_KeepsTheOldKey_WhenTheNewOneCannotBeChecked(ConnectionFailure failure, int? status)
    {
        var id = await ConnectAsync();
        _list = ModelListResult.Failed(failure, status);

        var result = await Service.ReplaceKeyAsync(id, "sk-new-key", Token);

        result!.Failure.ShouldBe(failure);
        (await StoredAsync()).Accounts[0].ApiKey.ShouldBe(Key);
        (await Service.ReplaceKeyAsync("gone", "sk", Token)).ShouldBeNull();
    }

    [Fact]
    public async Task TheView_ListsTheProvidersAndTheirModels_WithoutAnyKey()
    {
        var id = await ConnectAsync();
        await Service.KeepAsync(id, "vendor/big", Token);

        var view = await Service.GetAsync(Token);

        view.Accounts.ShouldHaveSingleItem().ShouldBe(new ProviderSummary(id, "OpenRouter", Router, HasKey: true, KeyUnreadable: false));
        var model = view.Providers.ShouldHaveSingleItem();
        (model.AccountId, model.Name, model.DisplayName, model.Context).ShouldBe((id, "OpenRouter", "Vendor: Big", 128_000));
        System.Text.Json.JsonSerializer.Serialize(view).ShouldNotContain(Key);
    }
}
