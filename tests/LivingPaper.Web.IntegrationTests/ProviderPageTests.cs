using System.Net;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// PAPER-112: the page of a provider (/settings/providers/{id}): searching its models and keeping some. It works with no
// script: the search is a form, the results come by thirty, and keeping a model is a form too.
public partial class ProviderPageTests
{
    private const string Key = "sk-provider-page-key-13579";

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    [GeneratedRegex(@"name=""__RequestVerificationToken""[^>]*value=""([^""]+)""")]
    private static partial Regex AntiforgeryToken();

    private sealed class Catalog : IModelCatalog
    {
        public ModelListResult Answer { get; set; } = ModelListResult.Found(
        [
            new CatalogModel("vendor/big") { Label = "Vendor: <Big>", Kind = ModelKind.Chat, Context = 128_000, InputPrice = 0.25m, OutputPrice = 2m },
            new CatalogModel("vendor/medium") { Kind = ModelKind.Chat, Context = 16_000, InputPrice = 0m, OutputPrice = 0m },
            new CatalogModel("vendor/tiny") { Kind = ModelKind.Chat, Context = 4_000 },
            new CatalogModel("baai/bge-m3") { Kind = ModelKind.Embedding, Context = 8_194, InputPrice = 0.01m },
            new CatalogModel("plain-model"),
        ]);

        public int Asked { get; private set; }

        public Task<ModelListResult> ListAsync(string baseUrl, string apiKey, CancellationToken cancellationToken)
        {
            Asked++;
            return Task.FromResult(Answer);
        }
    }

    private static LivingPaperFactory NewFactory(Catalog catalog) => LivingPaperFactory.With(configureServices: services =>
    {
        services.AddSingleton<IChatModelFactory>(new PongChatModelFactory());
        services.AddSingleton<IModelCatalog>(catalog);
        services.AddSingleton<IEmbeddingModelFactory>(new AddBookConsequencesTests.OneVectorFactory());
    });

    private static HttpClient NewClient(LivingPaperFactory factory) =>
        factory.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false, HandleCookies = true });

    private static LlmSettingsService Settings(LivingPaperFactory factory) => factory.Services.GetRequiredService<LlmSettingsService>();

    private static async Task<string> ConnectAsync(LivingPaperFactory factory) =>
        (await Settings(factory).ConnectAsync(new LlmProviderDraft("OpenRouter", "https://openrouter.ai/api/v1", Key, null), Token)).Provider!.Id;

    private static async Task<string> GetAsync(HttpClient client, string path, string? language = null)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, path);
        if (language is not null)
        {
            request.Headers.TryAddWithoutValidation("Accept-Language", language);
        }

        using var response = await client.SendAsync(request, Token);
        response.StatusCode.ShouldBe(HttpStatusCode.OK);
        return WebUtility.HtmlDecode(await response.Content.ReadAsStringAsync(Token));
    }

    private static async Task<HttpResponseMessage> PostAsync(HttpClient client, string provider, string handler, Dictionary<string, string> form, bool withToken = true)
    {
        if (withToken)
        {
            using var page = await client.GetAsync($"/settings/providers/{provider}", Token);
            form["__RequestVerificationToken"] = AntiforgeryToken().Match(await page.Content.ReadAsStringAsync(Token)).Groups[1].Value;
        }

        return await client.PostAsync($"/settings/providers/{provider}?handler={handler}", new FormUrlEncodedContent(form), Token);
    }

    // The names of the models of the list, in the order of the page.
    private static List<string> Names(string html) =>
        [.. Regex.Matches(html, @"<li class=""model"" data-model=""([^""]+)"">").Select(match => match.Groups[1].Value)];

    [Fact]
    public async Task ThePage_ListsTheModels_WithTheirUseContextAndPrice_AndSaysHowManyAreHidden()
    {
        using var factory = NewFactory(new Catalog());
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        var html = await GetAsync(client, $"/settings/providers/{id}");

        html.ShouldContain("<h1>OpenRouter</h1>");
        Names(html).ShouldBe(["vendor/big", "vendor/medium", "baai/bge-m3", "plain-model"]);
        html.ShouldContain("4 models.");
        html.ShouldContain("1 hidden: context too small to be used here.");
        html.ShouldContain("Chat and analysis");
        html.ShouldContain("Chat only");
        html.ShouldContain("Vectorization");
        html.ShouldContain("Use not given");
        html.ShouldContain("128k tokens of context");
        html.ShouldContain("$0.25 in, $2.00 out, per M tokens");
        html.ShouldContain("$0.01 per M tokens");
        html.ShouldContain("free");
        html.ShouldContain("price not given");
        html.ShouldNotContain(Key);
    }

    // The name comes from the provider: it is text, never markup, highlighted or not.
    [Theory]
    [InlineData("")]
    [InlineData("?q=big")]
    public async Task ANameFromTheProvider_IsNeverMarkup(string query)
    {
        using var factory = NewFactory(new Catalog());
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        var raw = await client.GetStringAsync($"/settings/providers/{id}{query}", Token);

        raw.ShouldNotContain("<Big>");
        raw.ShouldContain("&lt;");
    }

    [Fact]
    public async Task TheSearch_TheKindAndTheFreeOnes_FilterTheList_AndStayInTheForm()
    {
        using var factory = NewFactory(new Catalog());
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        var searched = await GetAsync(client, $"/settings/providers/{id}?q=big");
        var vectors = await GetAsync(client, $"/settings/providers/{id}?kind=embedding");
        var free = await GetAsync(client, $"/settings/providers/{id}?free=true");
        var none = await GetAsync(client, $"/settings/providers/{id}?q=zzzz");

        Names(searched).ShouldBe(["vendor/big"]);
        searched.ShouldContain("<mark>");
        searched.ShouldContain("value=\"big\"");
        Names(vectors).ShouldBe(["baai/bge-m3", "plain-model"]);
        Regex.IsMatch(vectors, @"value=""embedding""[^>]*checked").ShouldBeTrue();
        Names(free).ShouldBe(["vendor/medium"]);
        Names(none).ShouldBeEmpty();
        none.ShouldContain("No model to show.");
        none.ShouldContain($"href=\"/settings/providers/{id}\"");
    }

    [Fact]
    public async Task ALongList_ComesByThirty_WithALinkToShowMore_AndAsksTheProviderOnce()
    {
        var catalog = new Catalog { Answer = ModelListResult.Found([.. Enumerable.Range(1, 70).Select(number => $"model-{number:D2}")]) };
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        var first = await GetAsync(client, $"/settings/providers/{id}?q=model");
        var second = await GetAsync(client, $"/settings/providers/{id}?q=model&show=2");
        var last = await GetAsync(client, $"/settings/providers/{id}?q=model&show=999999");

        Names(first).Count.ShouldBe(30);
        first.ShouldContain("Show 30 more");
        first.ShouldContain("show=2");
        Names(second).Count.ShouldBe(60);
        second.ShouldContain("Show 10 more");
        Names(last).Count.ShouldBe(70);
        last.ShouldNotContain("more</a>");
        catalog.Asked.ShouldBe(1);
    }

    [Fact]
    public async Task KeepingAModel_SavesIt_FillsTheEmptyUses_AndSaysSo_ThenComesBackToTheSameSearch()
    {
        using var factory = NewFactory(new Catalog());
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        using var response = await PostAsync(client, id, "Keep", new() { ["model"] = "vendor/big", ["q"] = "big", ["kind"] = "chat" });

        response.StatusCode.ShouldBe(HttpStatusCode.Redirect);
        var back = response.Headers.Location!.OriginalString;
        back.ShouldStartWith($"/settings/providers/{id}?");
        back.ShouldContain("q=big");
        back.ShouldContain("kind=chat");
        var html = await GetAsync(client, back);
        html.ShouldContain("Vendor: <Big> was kept. It now does: book analysis, chat.");
        html.ShouldContain("1 model kept");
        Regex.IsMatch(html, @"<button type=""submit""[^>]*aria-pressed=""true""[^\n]*>Kept</button>").ShouldBeTrue();
        (await Settings(factory).GetAsync(Token)).ChatProviderId.ShouldNotBeNull();
    }

    [Fact]
    public async Task AKeptModel_CanBeRemovedFromTheSamePage()
    {
        using var factory = NewFactory(new Catalog());
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);
        var kept = (await Settings(factory).KeepAsync(id, "vendor/big", Token))!.Kept!.Id;

        using var response = await PostAsync(client, id, "Drop", new() { ["kept"] = kept });

        response.StatusCode.ShouldBe(HttpStatusCode.Redirect);
        (await Settings(factory).GetAsync(Token)).Providers.ShouldBeEmpty();
        (await GetAsync(client, response.Headers.Location!.OriginalString)).ShouldContain("was removed from your models.");
    }

    [Fact]
    public async Task AProviderWithNoList_LetsTheUserTypeAModel()
    {
        var catalog = new Catalog { Answer = ModelListResult.Failed(ConnectionFailure.NoModelList, 404) };
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        var html = await GetAsync(client, $"/settings/providers/{id}");
        using var empty = await PostAsync(client, id, "Type", new() { ["model"] = " " });
        using var typed = await PostAsync(client, id, "Type", new() { ["model"] = "llama3" });

        html.ShouldContain("This provider gives no list of its models.");
        html.ShouldContain("name=\"model\"");
        empty.StatusCode.ShouldBe(HttpStatusCode.OK);
        (await empty.Content.ReadAsStringAsync(Token)).ShouldContain("aria-invalid=\"true\"");
        typed.StatusCode.ShouldBe(HttpStatusCode.Redirect);
        var after = await GetAsync(client, typed.Headers.Location!.OriginalString);
        after.ShouldContain("llama3");
        after.ShouldContain("1 model kept");
    }

    [Fact]
    public async Task AListThatCannotBeHad_IsSaid_WithAWayToTryAgain()
    {
        var catalog = new Catalog();
        using var factory = NewFactory(catalog);
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);
        catalog.Answer = ModelListResult.Failed(ConnectionFailure.KeyRefused, 401);
        using var refreshed = await PostAsync(client, id, "Refresh", new());

        var html = await GetAsync(client, $"/settings/providers/{id}");

        refreshed.StatusCode.ShouldBe(HttpStatusCode.Redirect);
        html.ShouldContain("alert--error");
        html.ShouldContain("401");
        html.ShouldContain(">Try again</button>");
        html.ShouldNotContain("class=\"model\"");
    }

    [Fact]
    public async Task AnUnknownProvider_IsNotFound_AndAPostWithoutAntiforgeryTokenIsRefused()
    {
        using var factory = NewFactory(new Catalog());
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        using var unknown = await client.GetAsync("/settings/providers/0123456789abcdef0123456789abcdef", Token);
        using var forged = await PostAsync(client, id, "Keep", new() { ["model"] = "vendor/big" }, withToken: false);

        unknown.StatusCode.ShouldBe(HttpStatusCode.NotFound);
        forged.StatusCode.ShouldBe(HttpStatusCode.BadRequest);
        (await Settings(factory).GetAsync(Token)).Providers.ShouldBeEmpty();
    }

    [Fact]
    public async Task TheScriptThatMakesTheSearchInstant_IsOnThePage_AndTheTextsAreTranslated()
    {
        using var factory = NewFactory(new Catalog());
        using var client = NewClient(factory);
        var id = await ConnectAsync(factory);

        var html = await GetAsync(client, $"/settings/providers/{id}", "fr");

        html.ShouldContain("/js/provider.js");
        html.ShouldContain("data-model-search");
        html.ShouldContain("Gratuits seulement");
        html.ShouldNotContain("Free only");
    }
}
