using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using LivingPaper.Persistence;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// PAPER-37: what a visitor sees when a request cannot be answered. A form sent too late says so, an unexpected error has a
// page of its own with no detail of the exception, and the address that leads nowhere keeps its own page.
public class ErrorPagesTests
{
    private const string SecretDetail = "SECRET-DETAIL-OF-THE-EXCEPTION";

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private static HttpClient NewClient(LivingPaperFactory factory) =>
        factory.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false, HandleCookies = true });

    private static async Task<(HttpStatusCode Status, string Html)> SendAsync(HttpClient client, HttpMethod method, string path, HttpContent? content = null, string? language = null)
    {
        using var request = new HttpRequestMessage(method, path) { Content = content };
        if (language is not null)
        {
            request.Headers.TryAddWithoutValidation("Accept-Language", language);
        }

        using var response = await client.SendAsync(request, Token);
        return (response.StatusCode, WebUtility.HtmlDecode(await response.Content.ReadAsStringAsync(Token)));
    }

    // A library that cannot be read: any page that lists the books fails with an error nobody foresaw.
    private sealed class BrokenRepository(IBookRepository real) : IBookRepository
    {
        public Task<BookListing> ListAsync(CancellationToken cancellationToken) => throw new InvalidOperationException(SecretDetail);

        public Task<Book?> GetAsync(BookId id, CancellationToken cancellationToken) => real.GetAsync(id, cancellationToken);

        public Task SaveAsync(Book book, CancellationToken cancellationToken) => real.SaveAsync(book, cancellationToken);

        public Task<bool> DeleteAsync(BookId id, CancellationToken cancellationToken) => real.DeleteAsync(id, cancellationToken);
    }

    private static LivingPaperFactory NewBrokenFactory(string environment) => LivingPaperFactory.With(
        environment: environment,
        configureServices: services => services.AddSingleton<IBookRepository>(
            new BrokenRepository(new JsonBookRepository(Path.Combine(Path.GetTempPath(), "livingpaper-broken-" + Guid.NewGuid().ToString("N"))))));

    [Theory]
    [InlineData("/settings?handler=Select", "/settings")]
    [InlineData("/settings?handler=Models", "/settings")]
    [InlineData("/add", "/add")]
    [InlineData("/?handler=Delete", "/")]
    [InlineData("/books/some-book/characters/1", "/books/some-book/characters/1")]
    [InlineData("/language", "/")] // Nothing to show at this address by itself: back to the library.
    public async Task AFormSentWithoutAValidToken_IsSaidToBeExpired_WithTheWayToReloadItsPage(string address, string page)
    {
        using var factory = new LivingPaperFactory();
        using var client = NewClient(factory);

        var (status, html) = await SendAsync(client, HttpMethod.Post, address, new FormUrlEncodedContent(new Dictionary<string, string> { ["code"] = "404" }));

        status.ShouldBe(HttpStatusCode.BadRequest);
        html.ShouldContain("This form has expired");
        html.ShouldContain("Nothing was changed.");
        html.ShouldContain("The page had been open for too long. Reload it, then send the form again.");
        html.ShouldContain($"<a class=\"button\" href=\"{page}\">Reload the page</a>");
        html.ShouldNotContain("Page not found");
    }

    [Fact]
    public async Task TheExpiredForm_IsTranslated()
    {
        using var factory = new LivingPaperFactory();
        using var client = NewClient(factory);

        var (_, html) = await SendAsync(client, HttpMethod.Post, "/settings?handler=Select", new FormUrlEncodedContent([]), "fr");

        html.ShouldContain("<html lang=\"fr\"");
        html.ShouldContain("Ce formulaire a expiré");
    }

    [Fact]
    public async Task AFormThatCannotEvenBeRead_StillGetsAPage()
    {
        using var factory = new LivingPaperFactory();
        using var client = NewClient(factory);
        using var content = new ByteArrayContent(Encoding.UTF8.GetBytes("not a multipart body"));
        content.Headers.TryAddWithoutValidation("Content-Type", "multipart/form-data");

        var (status, html) = await SendAsync(client, HttpMethod.Post, "/add", content);

        status.ShouldBe(HttpStatusCode.BadRequest);
        html.ShouldContain("<main id=\"main\"");
    }

    [Fact]
    public async Task ARefusedRequest_ThatIsNotAnExpiredForm_GetsTheGenericPage_NotPageNotFound()
    {
        using var factory = new LivingPaperFactory();
        using var client = NewClient(factory);
        var token = Regex.Match((await SendAsync(client, HttpMethod.Get, "/settings")).Html, @"name=""__RequestVerificationToken""[^>]*value=""([^""]+)""").Groups[1].Value;
        token.ShouldNotBeEmpty();

        // A valid token, and a choice that names a model that does not exist: refused by the page itself.
        var (status, html) = await SendAsync(client, HttpMethod.Post, "/settings?handler=Select", new FormUrlEncodedContent(new Dictionary<string, string>
        {
            ["__RequestVerificationToken"] = token,
            ["analysis"] = "nope",
        }));

        status.ShouldBe(HttpStatusCode.BadRequest);
        html.ShouldContain("Something went wrong");
        html.ShouldNotContain("This form has expired");
        html.ShouldNotContain("Page not found");
    }

    [Fact]
    public async Task AnUnexpectedError_OutsideDevelopment_HasAPage_WithNoDetailOfTheException()
    {
        using var factory = NewBrokenFactory("Production");
        using var client = NewClient(factory);

        var (status, html) = await SendAsync(client, HttpMethod.Get, "/", language: "fr");

        status.ShouldBe(HttpStatusCode.InternalServerError);
        html.ShouldContain("<html lang=\"fr\"");
        html.ShouldContain("Une erreur s’est produite");
        html.ShouldContain("<main id=\"main\"");
        html.ShouldNotContain(SecretDetail);
        html.ShouldNotContain("InvalidOperationException");
        html.ShouldNotContain("BrokenRepository");
    }

    [Fact]
    public async Task AnAddressThatLeadsNowhere_KeepsItsOwnPage()
    {
        using var factory = new LivingPaperFactory();
        using var client = NewClient(factory);

        var (status, html) = await SendAsync(client, HttpMethod.Get, "/nothing-here");

        status.ShouldBe(HttpStatusCode.NotFound);
        html.ShouldContain("Page not found");
        html.ShouldNotContain("Something went wrong");
    }
}
