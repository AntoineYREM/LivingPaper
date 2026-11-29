using System.Net;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// PAPER-37: a form that is refused says so at the top of the page, in a summary that takes the focus without any script, with
// the way to the field to correct, which is marked in error.
public class ErrorSummaryTests
{
    private static CancellationToken Token => TestContext.Current.CancellationToken;

    // A provider that refuses to list its models, in the way a test asks.
    private sealed class RefusingCatalog : IModelCatalog
    {
        public ConnectionFailure Failure { get; set; } = ConnectionFailure.Unreachable;

        public Task<ModelListResult> ListAsync(string baseUrl, string apiKey, CancellationToken cancellationToken) =>
            Task.FromResult(ModelListResult.Failed(Failure, Failure == ConnectionFailure.KeyRefused ? 401 : null));
    }

    private static LivingPaperFactory NewFactory(RefusingCatalog? catalog = null) => LivingPaperFactory.With(configureServices: services =>
    {
        services.AddSingleton<IModelCatalog>(catalog ?? new RefusingCatalog());
        services.AddSingleton<IAnalysisScheduler>(new RecordingScheduler());
    });

    private static HttpClient NewClient(LivingPaperFactory factory) =>
        factory.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false, HandleCookies = true });

    private static async Task<string> PostAsync(HttpClient client, string page, string address, Dictionary<string, string> form)
    {
        var shown = await client.GetStringAsync(page, Token);
        form["__RequestVerificationToken"] = Regex.Match(shown, @"name=""__RequestVerificationToken""[^>]*value=""([^""]+)""").Groups[1].Value;
        using var response = await client.PostAsync(address, new FormUrlEncodedContent(form), Token);
        response.StatusCode.ShouldBe(HttpStatusCode.OK);
        return WebUtility.HtmlDecode(await response.Content.ReadAsStringAsync(Token));
    }

    private static string Summary(string html)
    {
        var summary = Regex.Match(html, @"<div class=""alert alert--error"" id=""error-summary"" role=""alert"" tabindex=""-1"" autofocus>.*?</div>", RegexOptions.Singleline);
        summary.Success.ShouldBeTrue("the page has no summary of the errors");
        summary.Index.ShouldBeLessThan(html.IndexOf("<section", StringComparison.Ordinal), "the summary is at the top of the page");
        Regex.Count(html, "role=\"alert\"").ShouldBe(1, "the error is said once");
        return summary.Value;
    }

    private static Dictionary<string, string> Model(string name = "Mine", string address = "http://127.0.0.1:9/v1") =>
        new() { ["preset"] = "other", ["name"] = name, ["baseUrl"] = address, ["apiKey"] = "a-key" };

    [Theory]
    [InlineData(ConnectionFailure.Unreachable, "Nothing answered at this address", "add-url")]
    [InlineData(ConnectionFailure.KeyRefused, "The key was refused (HTTP 401)", "add-key")]
    [InlineData(ConnectionFailure.InvalidResponse, "The provider answered, but not with a usable reply", "add-url")]
    public async Task AProviderThatIsRefused_IsSaidAtTheTop_WithTheWayToTheFieldToCorrect(ConnectionFailure failure, string message, string field)
    {
        using var factory = NewFactory(new RefusingCatalog { Failure = failure });
        using var client = NewClient(factory);

        var html = await PostAsync(client, "/settings", "/settings?handler=Connect", Model());
        var summary = Summary(html);

        summary.ShouldContain("The provider was not added");
        summary.ShouldContain(message);
        summary.ShouldContain($"<a href=\"#{field}\">Go to the field to correct</a>");
        Regex.IsMatch(html, $@"id=""{field}""[^>]*aria-invalid=""true""").ShouldBeTrue("the field is not marked in error");
        html.ShouldContain($"id=\"{field}-error\">Error: ");
    }

    [Fact]
    public async Task AFailureThatIsNoFieldsFault_HasNoWayToAField()
    {
        using var factory = NewFactory(new RefusingCatalog { Failure = ConnectionFailure.ProviderError });
        using var client = NewClient(factory);

        var summary = Summary(await PostAsync(client, "/settings", "/settings?handler=Connect", Model()));

        summary.ShouldContain("The provider was not added");
        summary.ShouldNotContain("Go to the field to correct");
    }

    [Fact]
    public async Task FieldsThatAreWrong_AreAllNamedInTheSummary_WhichLeadsToTheFirst()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var summary = Summary(await PostAsync(client, "/settings", "/settings?handler=Connect", Model(name: string.Empty, address: "ftp://nowhere")));

        summary.ShouldContain("Name: this field is required.");
        summary.ShouldContain("Address: the address must start with http:// or https://.");
        summary.ShouldContain("<a href=\"#add-name\">Go to the field to correct</a>");
    }

    [Fact]
    public async Task APageWithNothingWrong_HasNoSummary()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        (await client.GetStringAsync("/settings", Token)).ShouldNotContain("error-summary");
    }

    [Fact]
    public async Task ASheetThatIsRefused_IsSaidAtTheTop_WithTheWayToTheFieldToCorrect()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);
        await factory.Services.GetRequiredService<BookAnalysisWorker>().Recovered;
        var book = new Book(BookId.New(), "Cyrano", "cyrano.epub", DateTimeOffset.UtcNow) { Status = BookStatus.Done, UpdatedAt = DateTimeOffset.UtcNow };
        book.Characters.Add(new Character(1, "Cyrano", "A poet.", "I am Cyrano."));
        await factory.Services.GetRequiredService<IBookRepository>().SaveAsync(book, Token);
        var sheet = $"/books/{book.Id}/characters/1";

        var html = await PostAsync(client, sheet, sheet, new Dictionary<string, string> { ["name"] = "Cyrano", ["shortDescription"] = string.Empty, ["chatProfile"] = "I am Cyrano." });
        var summary = Summary(html);

        summary.ShouldContain("The sheet was not saved");
        summary.ShouldContain("Short description: this field is required.");
        summary.ShouldContain("<a href=\"#character-description\">Go to the field to correct</a>");
        html.ShouldContain("id=\"character-description-error\">Error: this field is required.");
    }
}
