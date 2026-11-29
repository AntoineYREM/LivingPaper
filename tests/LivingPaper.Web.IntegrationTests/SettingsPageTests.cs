using System.Net;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// The /settings page (PAPER-111), on the real application with a provider that never leaves the process: which model does
// what, the providers and their kept models, connecting a provider, replacing its key and deleting it. It works with no
// script. A key is typed in the page and must never come back in it.
public partial class SettingsPageTests
{
    private const string Key = "sk-page-secret-key-24680";

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    [GeneratedRegex(@"name=""__RequestVerificationToken""[^>]*value=""([^""]+)""")]
    private static partial Regex AntiforgeryToken();

    private sealed class Catalog : IModelCatalog
    {
        public ModelListResult Answer { get; set; } = ModelListResult.Found(
        [
            new CatalogModel("vendor/big") { Label = "Vendor: Big", Kind = ModelKind.Chat, Context = 128_000, InputPrice = 1m, OutputPrice = 2m },
            new CatalogModel("vendor/small") { Kind = ModelKind.Chat, Context = 16_000 },
            new CatalogModel("baai/bge-m3") { Kind = ModelKind.Embedding, Context = 8_194 },
        ]);

        public List<(string BaseUrl, string ApiKey)> Asked { get; } = [];

        public Task<ModelListResult> ListAsync(string baseUrl, string apiKey, CancellationToken cancellationToken)
        {
            Asked.Add((baseUrl, apiKey));
            return Task.FromResult(Answer);
        }
    }

    // By default it vectorizes; Refusal makes it answer an HTTP error instead.
    private sealed class Embeddings : IEmbeddingModelFactory
    {
        public int? Refusal { get; set; }

        public IEmbeddingModel Create(LlmProvider provider, bool retryPassingFailures = true) => new Model(this);

        private sealed class Model(Embeddings owner) : IEmbeddingModel
        {
            public Task<IReadOnlyList<float[]>> EmbedAsync(IReadOnlyList<string> texts, ChatUsageMeter? usage, CancellationToken cancellationToken) =>
                owner.Refusal is { } status
                    ? Task.FromException<IReadOnlyList<float[]>>(new ChatProviderException(ChatFailureKind.Http, "no vectors", status))
                    : Task.FromResult<IReadOnlyList<float[]>>([.. texts.Select(text => new float[] { text.Length, 1f })]);
        }
    }

    private static LivingPaperFactory NewFactory(Catalog? catalog = null, Embeddings? embeddings = null, string? dataDirectory = null) =>
        LivingPaperFactory.With(dataDirectory, services =>
        {
            services.AddSingleton<IChatModelFactory>(new PongChatModelFactory());
            services.AddSingleton<IModelCatalog>(catalog ?? new Catalog());
            services.AddSingleton<IEmbeddingModelFactory>(embeddings ?? new Embeddings());
        });

    private static HttpClient NewClient(LivingPaperFactory factory) =>
        factory.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false, HandleCookies = true });

    private static LlmSettingsService Settings(LivingPaperFactory factory) => factory.Services.GetRequiredService<LlmSettingsService>();

    private static async Task<string> GetAsync(HttpClient client, string path = "/settings", string? language = null)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, path);
        if (language is not null)
        {
            request.Headers.TryAddWithoutValidation("Accept-Language", language);
        }

        using var response = await client.SendAsync(request, Token);
        return WebUtility.HtmlDecode(await response.Content.ReadAsStringAsync(Token));
    }

    private static async Task<HttpResponseMessage> PostAsync(HttpClient client, string handler, Dictionary<string, string> form, bool withToken = true, string? language = null)
    {
        if (withToken)
        {
            using var page = await client.GetAsync("/settings?add=openrouter", Token);
            form["__RequestVerificationToken"] = AntiforgeryToken().Match(await page.Content.ReadAsStringAsync(Token)).Groups[1].Value;
        }

        using var request = new HttpRequestMessage(HttpMethod.Post, "/settings?handler=" + handler) { Content = new FormUrlEncodedContent(form) };
        if (language is not null)
        {
            request.Headers.TryAddWithoutValidation("Accept-Language", language);
        }

        return await client.SendAsync(request, Token);
    }

    private static async Task<string> BodyAsync(HttpResponseMessage response) =>
        WebUtility.HtmlDecode(await response.Content.ReadAsStringAsync(Token));

    private static Dictionary<string, string> Preset(string preset = "openrouter", string key = Key) => new() { ["preset"] = preset, ["apiKey"] = key };

    // A provider connected and the given models of its list kept. Returns the id of the provider.
    private static async Task<string> ConnectAsync(LivingPaperFactory factory, string name = "OpenRouter", params string[] kept)
    {
        var id = (await Settings(factory).ConnectAsync(new LlmProviderDraft(name, "https://openrouter.ai/api/v1", Key, null), Token)).Provider!.Id;
        foreach (var model in kept)
        {
            (await Settings(factory).KeepAsync(id, model, Token))!.Succeeded.ShouldBeTrue();
        }

        return id;
    }

    private static async Task<string> IdOfAsync(LivingPaperFactory factory, string model) =>
        (await Settings(factory).GetAsync(Token)).Providers.Single(provider => provider.Model == model).Id;

    // The row of a use in "Who does what".
    private static string Role(string html, string use) =>
        Regex.Match(html, $@"<li class=""role"" data-use=""{use}"">.*?</details>\s*</li>", RegexOptions.Singleline).Value;

    // ---- The first launch ----

    [Fact]
    public async Task WithNoProvider_ThePageProposesToConnectOne_AndNothingElse()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var html = await GetAsync(client);

        Regex.Count(html, @"<h1\b").ShouldBe(1);
        html.ShouldContain("Connect a provider, keep the models you like, then say which one does what.");
        foreach (var preset in new[] { "openrouter", "openai", "ollama", "other" })
        {
            html.ShouldContain($"href=\"/settings?add={preset}#add-provider\"");
        }

        html.ShouldNotContain("add=claude");
        html.ShouldNotContain("Who does what");
        html.ShouldContain("id=\"add-key\"");
        html.ShouldContain("type=\"password\"");
        html.ShouldNotContain("id=\"add-url\""); // The address of a known provider is not asked.
        html.ShouldNotContain("id=\"add-name\"");
        html.ShouldNotContain("class=\"tabs\"");
    }

    [Theory]
    [InlineData("ollama", false, true, "http://localhost:11434/v1")]
    [InlineData("other", true, true, "")]
    public async Task AServerOfOnesOwn_AsksForItsAddress(string preset, bool asksName, bool asksAddress, string address)
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var html = await GetAsync(client, $"/settings?add={preset}");

        html.Contains("id=\"add-name\"", StringComparison.Ordinal).ShouldBe(asksName);
        html.Contains("id=\"add-url\"", StringComparison.Ordinal).ShouldBe(asksAddress);
        Regex.IsMatch(html, $@"id=""add-url""[^>]*value=""{Regex.Escape(address)}""").ShouldBeTrue();
        html.ShouldContain("API key (optional)");
        Regex.IsMatch(html, $@"href=""/settings\?add={preset}#add-provider""[^>]*aria-current=""true""").ShouldBeTrue();
    }

    // ---- Connecting ----

    [Fact]
    public async Task ConnectingAKnownProvider_NeedsItsKeyOnly_AndLeadsToItsModels()
    {
        var catalog = new Catalog();
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);

        using var response = await PostAsync(client, "Connect", new() { ["preset"] = "openrouter", ["apiKey"] = Key, ["baseUrl"] = "https://elsewhere.example/v1" });

        response.StatusCode.ShouldBe(HttpStatusCode.Redirect);
        var account = (await Settings(factory).GetAsync(Token)).Accounts.ShouldHaveSingleItem();
        (account.Name, account.BaseUrl).ShouldBe(("OpenRouter", "https://openrouter.ai/api/v1")); // Never the address of the form.
        response.Headers.Location!.OriginalString.ShouldBe($"/settings/providers/{account.Id}");
        catalog.Asked.ShouldHaveSingleItem().ShouldBe(("https://openrouter.ai/api/v1", Key));
        (await GetAsync(client)).ShouldNotContain(Key);
    }

    [Fact]
    public async Task ASecondProviderOfTheSameKind_GetsItsOwnName()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory);

        using var response = await PostAsync(client, "Connect", Preset());

        response.StatusCode.ShouldBe(HttpStatusCode.Redirect);
        (await Settings(factory).GetAsync(Token)).Accounts.Select(account => account.Name).ShouldBe(["OpenRouter", "OpenRouter 2"]);
    }

    [Theory]
    [InlineData(ConnectionFailure.KeyRefused, 401, "The key was refused (HTTP 401)")]
    [InlineData(ConnectionFailure.ProviderError, 500, "The provider reported an error (HTTP 500)")]
    [InlineData(ConnectionFailure.Unreachable, null, "Nothing answered at this address")]
    public async Task AProviderThatDoesNotAccept_IsNotSaved_AndThePageSaysWhy_WithoutTheKey(ConnectionFailure failure, int? status, string expected)
    {
        using var factory = NewFactory(new Catalog { Answer = ModelListResult.Failed(failure, status) });
        using var client = NewClient(factory);

        using var response = await PostAsync(client, "Connect", Preset());
        var html = await BodyAsync(response);

        response.StatusCode.ShouldBe(HttpStatusCode.OK);
        html.ShouldContain(expected);
        html.ShouldContain("The provider was not added");
        html.ShouldNotContain(Key);
        (await Settings(factory).GetAsync(Token)).Accounts.ShouldBeEmpty();
    }

    [Fact]
    public async Task AnEmptyKey_IsSaidBesideItsField_ForAProviderThatNeedsOne_WithoutAskingIt()
    {
        var catalog = new Catalog();
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);

        using var response = await PostAsync(client, "Connect", Preset(key: " "));
        var html = await BodyAsync(response);

        Regex.IsMatch(html, @"id=""add-key""[^>]*aria-invalid=""true""").ShouldBeTrue();
        html.ShouldContain("id=\"add-key-error\">Error: this field is required.");
        catalog.Asked.ShouldBeEmpty();
    }

    [Fact]
    public async Task WrongFields_AreShownAgainWithWhatWasTyped_ExceptTheKey()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        using var response = await PostAsync(client, "Connect", new() { ["preset"] = "other", ["name"] = "", ["baseUrl"] = "ftp://files.example.com", ["apiKey"] = Key });
        var html = await BodyAsync(response);

        html.ShouldContain("value=\"ftp://files.example.com\"");
        Regex.Count(html, "aria-invalid=\"true\"").ShouldBe(2);
        html.ShouldContain("<a href=\"#add-name\">Go to the field to correct</a>");
        html.ShouldNotContain(Key);
    }

    [Fact]
    public async Task AnUnknownPreset_IsRefused()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        using var response = await PostAsync(client, "Connect", Preset("claude"));

        response.StatusCode.ShouldBe(HttpStatusCode.BadRequest);
    }

    // ---- Who does what ----

    [Fact]
    public async Task EachUse_SaysItsModelAndProvider_WhatItNeeds_AndOffersOnlyTheModelsThatFit()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory, "OpenRouter", "vendor/big", "vendor/small");

        var html = await GetAsync(client);

        var analysis = Role(html, "analysis");
        analysis.ShouldContain("Vendor: Big");
        analysis.ShouldContain("through OpenRouter");
        analysis.ShouldContain("64,000 tokens");
        analysis.ShouldNotContain("vendor/small"); // Too small to read books.
        analysis.ShouldContain("aria-current=\"true\"");
        Role(html, "chat").ShouldContain("vendor/small");
        var embedding = Role(html, "embedding");
        embedding.ShouldContain("None");
        embedding.ShouldContain("None of the models you kept can do this.");
        embedding.ShouldContain("?kind=embedding");
        html.ShouldNotContain(Key);
    }

    [Fact]
    public async Task AUseWithNoModel_SaysItIsOff()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory);

        var html = await GetAsync(client);

        Role(html, "analysis").ShouldContain("No model: this is off");
        Role(html, "chat").ShouldContain("No model: this is off");
        Role(html, "embedding").ShouldNotContain("No model: this is off"); // Optional.
    }

    [Fact]
    public async Task ChoosingAModel_SavesIt_AndSaysSo_AndNoneTurnsTheUseOff()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory, "OpenRouter", "vendor/big", "vendor/small");
        var small = await IdOfAsync(factory, "vendor/small");

        using var chosen = await PostAsync(client, "Select", new() { ["use"] = "chat", ["model"] = small });
        var after = await GetAsync(client, chosen.Headers.Location!.OriginalString);
        using var none = await PostAsync(client, "Select", new() { ["use"] = "analysis", ["model"] = "" });
        var off = await GetAsync(client, none.Headers.Location!.OriginalString);

        chosen.StatusCode.ShouldBe(HttpStatusCode.Redirect);
        after.ShouldContain("Chat: vendor/small was chosen.");
        off.ShouldContain("Nothing is chosen for book analysis.");
        var view = await Settings(factory).GetAsync(Token);
        view.ChatProviderId.ShouldBe(small);
        view.AnalysisProviderId.ShouldBeNull();
    }

    [Theory]
    [InlineData("analysis", "vendor/small")] // Too small.
    [InlineData("chat", "unknown")]
    [InlineData("nothing", "vendor/big")]
    public async Task AChoiceThatCannotBe_IsRefused_AndChangesNothing(string use, string model)
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory, "OpenRouter", "vendor/big", "vendor/small");
        var before = await Settings(factory).GetAsync(Token);
        var id = model == "unknown" ? "nope" : await IdOfAsync(factory, model);

        using var response = await PostAsync(client, "Select", new() { ["use"] = use, ["model"] = id });

        response.StatusCode.ShouldBe(HttpStatusCode.BadRequest);
        var view = await Settings(factory).GetAsync(Token);
        (view.AnalysisProviderId, view.ChatProviderId).ShouldBe((before.AnalysisProviderId, before.ChatProviderId));
    }

    [Theory]
    [InlineData(400, "cannot turn text into vectors (HTTP 400)")]
    [InlineData(503, "The provider reported an error (HTTP 503)")]
    public async Task AModelThatFailsItsTryForVectorization_IsNotChosen_AndItsListStaysOpen(int status, string expected)
    {
        var embeddings = new Embeddings();
        using var factory = NewFactory(embeddings: embeddings);
        using var client = NewClient(factory);
        await ConnectAsync(factory, "OpenRouter", "baai/bge-m3");
        var id = await IdOfAsync(factory, "baai/bge-m3");
        await Settings(factory).SelectForEmbeddingAsync(null, Token);
        embeddings.Refusal = status;

        using var response = await PostAsync(client, "Select", new() { ["use"] = "embedding", ["model"] = id });
        var html = await BodyAsync(response);

        response.StatusCode.ShouldBe(HttpStatusCode.OK);
        html.ShouldContain("baai/bge-m3 was not chosen for vectorization");
        html.ShouldContain(expected);
        Role(html, "embedding").ShouldContain("<details class=\"picker\" open");
        (await Settings(factory).GetAsync(Token)).EmbeddingProviderId.ShouldBeNull();
    }

    // ---- The providers ----

    [Fact]
    public async Task EachProvider_ShowsItsAddress_ItsKeyState_AndItsKeptModels_WithTheirUses()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory, "OpenRouter", "vendor/big");

        var html = await GetAsync(client);

        html.ShouldContain("https://openrouter.ai/api/v1");
        html.ShouldContain("Key saved, never shown again.");
        html.ShouldContain($"href=\"/settings/providers/{id}\"");
        html.ShouldContain("<span class=\"tag\">Book analysis</span>");
        html.ShouldContain("<span class=\"tag\">Chat</span>");
        html.ShouldContain("This deletes the saved key of OpenRouter and its models.");
        html.ShouldNotContain("onclick");
        html.ShouldNotContain("confirm(");
    }

    [Fact]
    public async Task RemovingAKeptModel_SaysWhichUsesNeedAnotherOne()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory, "OpenRouter", "vendor/big");

        using var response = await PostAsync(client, "Drop", new() { ["model"] = await IdOfAsync(factory, "vendor/big") });
        var html = await GetAsync(client, response.Headers.Location!.OriginalString);

        html.ShouldContain("Vendor: Big was removed. Choose another model for: book analysis, chat.");
        html.ShouldContain("No model kept yet.");
    }

    [Fact]
    public async Task ReplacingTheKey_KeepsTheModels_AndNeverShowsIt()
    {
        var catalog = new Catalog();
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory, "OpenRouter", "vendor/big");

        using var response = await PostAsync(client, "Key", new() { ["id"] = id, ["apiKey"] = "sk-the-new-key" });
        var html = await GetAsync(client, response.Headers.Location!.OriginalString);

        html.ShouldContain("The key of OpenRouter was replaced.");
        html.ShouldNotContain("sk-the-new-key");
        catalog.Asked[^1].ApiKey.ShouldBe("sk-the-new-key");
        (await Settings(factory).GetChatProviderAsync(Token))!.ApiKey.ShouldBe("sk-the-new-key");
    }

    [Fact]
    public async Task ANewKeyThatIsRefused_LeavesTheOldOne_AndSaysSoBesideTheField()
    {
        var catalog = new Catalog();
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory, "OpenRouter", "vendor/big");
        catalog.Answer = ModelListResult.Failed(ConnectionFailure.KeyRefused, 401);

        using var response = await PostAsync(client, "Key", new() { ["id"] = id, ["apiKey"] = "sk-the-new-key" });
        var html = await BodyAsync(response);

        html.ShouldContain("The key was not replaced");
        html.ShouldContain("The key was refused (HTTP 401)");
        Regex.IsMatch(html, $@"id=""key-{id}""[^>]*aria-invalid=""true""").ShouldBeTrue();
        html.ShouldNotContain("sk-the-new-key");
        (await Settings(factory).GetChatProviderAsync(Token))!.ApiKey.ShouldBe(Key);
    }

    [Fact]
    public async Task DeletingAProvider_RemovesItsKeyAndItsModels()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory, "OpenRouter", "vendor/big");

        using var response = await PostAsync(client, "Delete", new() { ["id"] = id });
        var html = await GetAsync(client, response.Headers.Location!.OriginalString);

        html.ShouldContain("OpenRouter was deleted.");
        var file = await File.ReadAllTextAsync(Path.Combine(factory.DataDirectory, "settings.json"), Token);
        file.ShouldNotContain("protectedApiKey");
        file.ShouldNotContain("vendor/big");
    }

    [Theory]
    [InlineData("Delete", "id")]
    [InlineData("Drop", "model")]
    [InlineData("Key", "id")]
    public async Task SomethingThatDoesNotExist_IsNotFound(string handler, string field)
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory);

        using var response = await PostAsync(client, handler, new() { [field] = "nope", ["apiKey"] = "k" });

        response.StatusCode.ShouldBe(HttpStatusCode.NotFound);
    }

    [Fact]
    public async Task AKeyThatCannotBeReadAnyMore_IsSaid_WithTheWayToReplaceIt()
    {
        using var first = NewFactory();
        await ConnectAsync(first, "OpenRouter", "vendor/big");
        foreach (var file in Directory.GetFiles(Path.Combine(first.DataDirectory, "keys")))
        {
            File.Delete(file); // The encryption keys are lost: the saved key cannot be decrypted.
        }

        using var second = NewFactory(dataDirectory: first.DataDirectory);
        using var client = NewClient(second);
        var html = await GetAsync(client);

        html.ShouldContain("The saved key can no longer be read. Replace it.");
        Role(html, "chat").ShouldContain("The key can no longer be read: this is off");
        html.ShouldNotContain(Key);
    }

    [Fact]
    public async Task EveryFormOfThePage_CarriesTheAntiforgeryToken_AndAPostWithoutItIsRefused()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory, "OpenRouter", "vendor/big");

        var html = await GetAsync(client, "/settings?add=openrouter");
        var forms = Regex.Matches(html, @"<form\b[^>]*method=""post""[\s\S]*?</form>").Select(match => match.Value)
            .Where(form => !form.Contains("/language", StringComparison.OrdinalIgnoreCase)).ToList();
        using var forged = await PostAsync(client, "Connect", Preset(), withToken: false);

        forms.Count.ShouldBeGreaterThanOrEqualTo(6); // Three uses, remove, key, delete, connect.
        forms.ShouldAllBe(form => form.Contains("__RequestVerificationToken", StringComparison.Ordinal));
        forged.StatusCode.ShouldBe(HttpStatusCode.BadRequest);
    }

    [Fact]
    public async Task TheKey_NeverReachesTheLogs()
    {
        var catalog = new Catalog();
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);
        (await PostAsync(client, "Connect", Preset())).Dispose();
        catalog.Answer = ModelListResult.Failed(ConnectionFailure.KeyRefused, 401);
        (await PostAsync(client, "Connect", Preset())).Dispose();

        factory.Logs.Entries.ShouldAllBe(entry => !entry.Message.Contains(Key, StringComparison.Ordinal));
    }

    // ---- When the passages of the books cannot be kept ----

    // An index that reports a problem; the page asks nothing else of it.
    private sealed class BrokenPassageIndex(PassageIndexProblem problem) : IPassageIndex
    {
        public PassageIndexProblem? Check() => problem;

        public Task SavePassagesAsync(BookKey book, IReadOnlyList<StoredPassage> passages, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task SaveVectorsAsync(BookKey book, string embeddingModel, IReadOnlyList<float[]> vectors, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<PassageIndexState?> GetStateAsync(BookKey book, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<IReadOnlyList<StoredPassage>> GetPassagesAsync(BookKey book, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<IReadOnlyList<FoundPassage>> SearchAsync(BookKey book, float[] query, int count, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task DeleteAsync(BookKey book, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task SaveUncheckedVectorsAsync(BookKey book, string embeddingModel, IReadOnlyList<float[]> vectors, CancellationToken cancellationToken) =>
            throw new NotSupportedException();

        public Task MarkCheckedAsync(BookKey book, CancellationToken cancellationToken) => throw new NotSupportedException();

        public Task<IReadOnlyList<float[]>> GetVectorsAsync(BookKey book, CancellationToken cancellationToken) => throw new NotSupportedException();
    }

    [Fact]
    public async Task TheRealIndex_CanBeUsed_SoThePageShowsNoWarning_AndCreatesNoFile()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await ConnectAsync(factory);

        var html = await GetAsync(client);

        factory.Services.GetRequiredService<IPassageIndex>().Check().ShouldBeNull();
        html.ShouldNotContain("Passages of books cannot be used");
        File.Exists(Path.Combine(factory.DataDirectory, "rag.db")).ShouldBeFalse();
    }

    [Theory]
    [InlineData(PassageIndexProblem.ExtensionMissing, "SQLite or its vector extension cannot be loaded on this computer")]
    [InlineData(PassageIndexProblem.FileUnusable, "The file rag.db of the data folder cannot be used")]
    public async Task WhenThePassagesCannotBeKept_ThePageSaysSo_AndThatCharactersStillUseTheStory(PassageIndexProblem problem, string expected)
    {
        using var factory = LivingPaperFactory.With(configureServices: services =>
        {
            services.AddSingleton<IModelCatalog>(new Catalog());
            services.AddSingleton<IPassageIndex>(new BrokenPassageIndex(problem));
        });
        using var client = NewClient(factory);
        await ConnectAsync(factory);

        var html = await GetAsync(client);

        html.ShouldContain("Passages of books cannot be used");
        html.ShouldContain(expected);
        html.ShouldContain("characters use the story of the book");
    }

    [Theory]
    [MemberData(nameof(LanguageCodes))]
    public void EveryProblemOfThePassages_HasItsText(string language)
    {
        var texts = Texts(language);

        foreach (var problem in Enum.GetNames<PassageIndexProblem>())
        {
            texts.Keys.ShouldContain("settings.passages." + char.ToLowerInvariant(problem[0]) + problem[1..], $"{language}.json lacks the text of the problem '{problem}'");
        }
    }

    // ---- When the settings file cannot be used ----

    [Fact]
    public async Task AnUnusableSettingsFile_ShowsAClearError_WithoutItsContent_AndLeavesTheFileAlone()
    {
        using var factory = NewFactory();
        var path = Path.Combine(factory.DataDirectory, "settings.json");
        await File.WriteAllTextAsync(path, "{ SECRET-LOOKING TEXT, not json", Token);
        using var client = NewClient(factory);

        using var response = await client.GetAsync("/settings", Token);
        var html = await BodyAsync(response);

        response.StatusCode.ShouldBe(HttpStatusCode.InternalServerError);
        html.ShouldContain("settings.json");
        html.ShouldContain("cannot be used");
        html.ShouldNotContain("SECRET-LOOKING");
        (await File.ReadAllTextAsync(path, Token)).ShouldBe("{ SECRET-LOOKING TEXT, not json");
    }

    // ---- Language and navigation ----

    [Fact]
    public async Task ThePage_IsTranslated()
    {
        using var factory = NewFactory(new Catalog { Answer = ModelListResult.Failed(ConnectionFailure.KeyRefused, 401) });
        using var client = NewClient(factory);

        var empty = await GetAsync(client, language: "fr");
        using var refused = await PostAsync(client, "Connect", Preset(), language: "fr");
        var failure = await BodyAsync(refused);

        empty.ShouldContain("<html lang=\"fr\"");
        empty.ShouldContain("Connecter et voir les modèles");
        failure.ShouldContain("La clé a été refusée (HTTP 401)");
        empty.ShouldNotContain("Connect and see the models");
        failure.ShouldNotContain("The key was refused");
    }

    [Fact]
    public async Task TheRunningHead_LinksToTheSettings_AndMarksThePageYouAreOn()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        Regex.IsMatch(await GetAsync(client), @"<a[^>]*href=""/settings""[^>]*aria-current=""page""").ShouldBeTrue();
        Regex.IsMatch(await GetAsync(client, "/"), @"<a[^>]*href=""/settings""[^>]*>Settings</a>").ShouldBeTrue();
        Regex.IsMatch(await GetAsync(client, "/"), @"<a[^>]*href=""/settings""[^>]*aria-current=""page""").ShouldBeFalse();
        (await GetAsync(client)).ShouldContain("value=\"/settings\""); // The language switcher comes back here.
    }

    // ---- The texts ----

    // The interface turns every code of the domain and every kind of failure into a sentence: a code added later without
    // its text fails here, in every language.
    public static TheoryData<string> LanguageCodes() => ["en", "fr"];

    private static IReadOnlyDictionary<string, string> Texts(string language) =>
        LivingPaper.Web.Localization.TranslationFile.Parse(
            File.ReadAllText(Path.Combine(RepositoryFiles.Find(Path.Combine("src", "LivingPaper.Web")), "Resources", language + ".json")),
            language + ".json");

    [Theory]
    [MemberData(nameof(LanguageCodes))]
    public void EveryErrorCodeOfAField_HasItsText(string language)
    {
        var codes = typeof(LlmProviderErrors).GetFields().Where(field => field.IsLiteral).Select(field => (string)field.GetRawConstantValue()!).ToList();
        var texts = Texts(language);

        codes.ShouldNotBeEmpty();
        foreach (var code in codes.Where(code => code != LlmProviderErrors.TooMany))
        {
            texts.Keys.ShouldContain("settings.error." + code, $"{language}.json lacks the text of the error code '{code}'");
        }

        texts.Keys.ShouldContain("settings.tooMany");
        texts.Keys.ShouldContain("settings.tooManyModels");
    }

    [Theory]
    [MemberData(nameof(LanguageCodes))]
    public void EveryKindOfConnectionFailure_HasItsText(string language)
    {
        var texts = Texts(language);

        foreach (var failure in Enum.GetNames<ConnectionFailure>())
        {
            texts.Keys.ShouldContain("settings.failure." + char.ToLowerInvariant(failure[0]) + failure[1..], $"{language}.json lacks the text of the failure '{failure}'");
        }

        texts.Keys.ShouldContain("settings.failure.cannotVectorize");
    }
}
