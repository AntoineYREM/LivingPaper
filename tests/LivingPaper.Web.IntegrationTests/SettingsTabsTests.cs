using System.Net;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// PAPER-103: the settings in three tabs, one per part. The tabs are links: the page of a tab is made by the server.
public class SettingsTabsTests
{
    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private sealed class OneModelCatalog : IModelCatalog
    {
        public Task<ModelListResult> ListAsync(string baseUrl, string apiKey, CancellationToken cancellationToken) =>
            Task.FromResult(ModelListResult.Found(["gpt-5-nano"]));
    }

    private static LivingPaperFactory NewFactory() => LivingPaperFactory.With(configureServices: services =>
    {
        services.AddSingleton<IChatModelFactory>(new PongChatModelFactory());
        services.AddSingleton<IModelCatalog>(new OneModelCatalog());
    });

    private static HttpClient NewClient(LivingPaperFactory factory) =>
        factory.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false, HandleCookies = true });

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

    private static async Task<HttpResponseMessage> PostAsync(HttpClient client, string handler, Dictionary<string, string> form)
    {
        var page = await client.GetStringAsync("/settings?tab=add", Token);
        form["__RequestVerificationToken"] = Regex.Match(page, @"name=""__RequestVerificationToken""[^>]*value=""([^""]+)""").Groups[1].Value;
        return await client.PostAsync("/settings?handler=" + handler, new FormUrlEncodedContent(form), Token);
    }

    // The tab the page says it is on.
    private static string CurrentTab(string html) =>
        Regex.Match(html, @"<a href=""/settings\?tab=([a-z]+)"" aria-current=""page"">").Groups[1].Value;

    // The parts of the settings that the page holds.
    private static string[] Parts(string html) =>
        [.. Regex.Matches(html, @"<section aria-labelledby=""(choose|models|add)""").Select(match => match.Groups[1].Value)];

    private static async Task AddModelAsync(LivingPaperFactory factory) =>
        (await factory.Services.GetRequiredService<LlmSettingsService>().AddAsync(new LlmProviderDraft("Mine", "https://api.openai.com/v1", "sk-tabs-key", "gpt-5-nano"), Token)).Succeeded.ShouldBeTrue();

    [Fact]
    public async Task TheThreeTabs_AreLinks_InOrder()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var html = await GetAsync(client, "/settings");

        var tabs = Regex.Match(html, @"<nav class=""tabs"" aria-label=""Parts of the settings"">.*?</nav>", RegexOptions.Singleline).Value;
        Regex.Matches(tabs, @"href=""/settings\?tab=([a-z]+)""[^>]*>([^<]+)</a>")
            .Select(match => (match.Groups[1].Value, match.Groups[2].Value))
            .ShouldBe([("choose", "Who does what"), ("models", "My models"), ("add", "Add a model")]);
    }

    [Fact]
    public async Task WithNoModel_ThePageOpensOnTheTabThatAddsOne()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var html = await GetAsync(client, "/settings");

        CurrentTab(html).ShouldBe("add");
        Parts(html).ShouldBe(["add"]);
        html.ShouldContain("id=\"llm-name\"");
    }

    [Fact]
    public async Task WithAModel_ThePageOpensOnWhoDoesWhat()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await AddModelAsync(factory);

        var html = await GetAsync(client, "/settings");

        CurrentTab(html).ShouldBe("choose");
        Parts(html).ShouldBe(["choose"]);
        html.ShouldContain("id=\"llm-analysis\"");
    }

    [Theory]
    [InlineData("choose")]
    [InlineData("models")]
    [InlineData("add")]
    public async Task EachTab_ShowsItsPartAlone(string tab)
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await AddModelAsync(factory);

        var html = await GetAsync(client, "/settings?tab=" + tab);

        CurrentTab(html).ShouldBe(tab);
        Parts(html).ShouldBe([tab]);
    }

    [Fact]
    public async Task AnUnknownTab_IsTheOneThePageOpensOn()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await AddModelAsync(factory);

        CurrentTab(await GetAsync(client, "/settings?tab=nothing")).ShouldBe("choose");
    }

    [Fact]
    public async Task WhoDoesWhat_WithNoModel_LeadsToTheTabThatAddsOne()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var html = await GetAsync(client, "/settings?tab=choose");

        html.ShouldContain("No language model is saved yet");
        html.ShouldContain("<a class=\"button\" href=\"/settings?tab=add\">Add a model</a>");
        html.ShouldNotContain("id=\"llm-analysis\"");
    }

    [Fact]
    public async Task TheSecondStepOfAddingAModel_StaysOnItsTab_ThenLeadsToWhoDoesWhat()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        using var fetched = await PostAsync(client, "Models", new Dictionary<string, string> { ["name"] = "Mine", ["baseUrl"] = "https://api.openai.com/v1", ["apiKey"] = "sk-tabs-key" });
        var draft = fetched.Headers.Location!.OriginalString;
        var second = await GetAsync(client, draft);
        using var saved = await PostAsync(client, "Add", new Dictionary<string, string> { ["draft"] = Regex.Match(draft, "draft=([0-9a-f]+)").Groups[1].Value, ["model"] = "gpt-5-nano" });
        var after = await GetAsync(client, saved.Headers.Location!.OriginalString);

        CurrentTab(second).ShouldBe("add");
        second.ShouldContain("id=\"llm-model\"");
        CurrentTab(after).ShouldBe("choose");
        after.ShouldContain("Mine was added.");
    }

    [Fact]
    public async Task DeletingAModel_ComesBackToTheList()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await AddModelAsync(factory);
        var id = (await factory.Services.GetRequiredService<LlmSettingsService>().GetAsync(Token)).Providers[0].Id;

        using var deleted = await PostAsync(client, "Delete", new Dictionary<string, string> { ["id"] = id });
        var after = await GetAsync(client, deleted.Headers.Location!.OriginalString);

        CurrentTab(after).ShouldBe("models");
        after.ShouldContain("Mine was deleted.");
    }

    [Fact]
    public async Task ARefusedModel_IsShownOnTheTabThatAddsOne_EvenWithModelsSaved()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await AddModelAsync(factory);

        using var refused = await PostAsync(client, "Models", new Dictionary<string, string> { ["name"] = string.Empty, ["baseUrl"] = "https://api.openai.com/v1" });
        var html = WebUtility.HtmlDecode(await refused.Content.ReadAsStringAsync(Token));

        CurrentTab(html).ShouldBe("add");
        html.ShouldContain("id=\"error-summary\"");
        html.ShouldContain("id=\"llm-name\"");
    }

    [Fact]
    public async Task TheTabs_AreTranslated()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var html = await GetAsync(client, "/settings", "fr");

        html.ShouldContain(">Qui fait quoi</a>");
        html.ShouldContain(">Mes modèles</a>");
        html.ShouldContain(">Ajouter un modèle</a>");
    }
}
