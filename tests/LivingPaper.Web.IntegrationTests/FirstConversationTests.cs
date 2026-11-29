using System.Net;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using LivingPaper.Persistence;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// PAPER-100: the way to the first conversation. An empty library leads to the examples, the page of a book opens on its
// characters, the sheet of a character on its chat button; with no model to chat, one note stands for the chat buttons.
public class FirstConversationTests
{
    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private static LivingPaperFactory NewFactory() =>
        LivingPaperFactory.With(configureServices: services => services.AddSingleton<IAnalysisScheduler>(new RecordingScheduler()));

    private static HttpClient NewClient(LivingPaperFactory factory) =>
        factory.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false, HandleCookies = true });

    // The content of the page, without its running head and folio, with its entities read.
    private static async Task<string> MainAsync(HttpClient client, string path, string? acceptLanguage = null)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, path);
        if (acceptLanguage is not null)
        {
            request.Headers.TryAddWithoutValidation("Accept-Language", acceptLanguage);
        }

        using var response = await client.SendAsync(request, Token);
        response.StatusCode.ShouldBe(HttpStatusCode.OK);
        var html = WebUtility.HtmlDecode(await response.Content.ReadAsStringAsync(Token));
        return Regex.Match(html, @"<main.*</main>", RegexOptions.Singleline) is { Success: true } main ? main.Value : html;
    }

    private static Book Made(string title = "Cyrano")
    {
        var book = new Book(BookId.New(), title, "cyrano.epub", DateTimeOffset.UtcNow.AddMinutes(-30)) { Status = BookStatus.Done, Summary = "France, 1640. A tragicomedy.", UpdatedAt = DateTimeOffset.UtcNow };
        book.Characters.AddRange([new Character(1, "Cyrano", "A poet with a long nose.", "I am Cyrano."), new Character(2, "Roxane", "His cousin.", "I am Roxane.")]);
        return book;
    }

    private static async Task<Book> SeedAsync(LivingPaperFactory factory)
    {
        await factory.Services.GetRequiredService<BookAnalysisWorker>().Recovered;
        var book = Made();
        await factory.Services.GetRequiredService<IBookRepository>().SaveAsync(book, Token);
        return book;
    }

    private static async Task<Book> PutExampleAsync(LivingPaperFactory factory)
    {
        var book = Made();
        var scratch = Path.Combine(Path.GetTempPath(), "livingpaper-example-" + Guid.NewGuid().ToString("N"));
        await new JsonBookRepository(scratch).SaveAsync(book, Token);
        File.Move(Path.Combine(scratch, book.Id + ".json"), Path.Combine(factory.ExamplesDirectory, "cyrano.json"));
        Directory.Delete(scratch, recursive: true);
        return book;
    }

    private static LivingPaperFactory WithAChatModel() => LivingPaperFactory.With(configureServices: services =>
    {
        services.AddSingleton<IAnalysisScheduler>(new RecordingScheduler());
        services.AddSingleton<IChatModelFactory>(new PongChatModelFactory());
    });

    // The links and buttons drawn as the ink slab: "button" with neither "button--quiet" nor "button--danger".
    private static List<string> InkButtons(string html) =>
        [.. Regex.Matches(html, @"<(?:a|button)\b[^>]*class=""([^""]*)""")
            .Select(match => match.Groups[1].Value)
            .Where(classes => classes.Split(' ').Contains("button") && !classes.Contains("button--quiet") && !classes.Contains("button--danger"))];

    private static int At(string html, string text)
    {
        var index = html.IndexOf(text, StringComparison.Ordinal);
        index.ShouldBeGreaterThanOrEqualTo(0, $"the page does not hold \"{text}\"");
        return index;
    }

    // ---- The empty library ----

    [Theory]
    [InlineData("/")]
    [InlineData("/?handler=List")]
    public async Task AnEmptyLibrary_LeadsToTheExamples_WithOneInkButton_ThenAddAndImport(string path)
    {
        using var factory = NewFactory();
        await PutExampleAsync(factory);
        using var client = NewClient(factory);

        var html = await MainAsync(client, path);

        html.ShouldContain("Meet a character first.");
        html.ShouldContain("Public-domain books are ready to try. Or add your own, an EPUB or a PDF.");
        html.ShouldContain("<a class=\"button\" href=\"/examples\">Try an example</a>");
        html.ShouldContain("<a class=\"button button--quiet\" href=\"/add\">Add a book</a>");
        html.ShouldContain("<a class=\"button button--quiet\" href=\"/import\">Import a book</a>");
        InkButtons(html).Count.ShouldBe(1);
        At(html, "Try an example").ShouldBeLessThan(At(html, "Add a book"));
        html.ShouldNotContain("Your library is empty");
    }

    [Fact]
    public async Task AnEmptyLibrary_WithNoExample_StaysAsItWas()
    {
        using var factory = NewFactory();
        using var client = NewClient(factory);

        var html = await MainAsync(client, "/");

        html.ShouldContain("Your library is empty.");
        html.ShouldContain("<a class=\"button\" href=\"/add\">Add a book</a>");
        html.ShouldNotContain("href=\"/examples\"");
    }

    // With books, what adds one is at the top of the page, not under a list that grows.
    [Fact]
    public async Task ALibraryWithBooks_OffersToAddAndImport_AtTheTop_Once()
    {
        using var factory = NewFactory();
        await SeedAsync(factory);
        using var client = NewClient(factory);

        var html = await MainAsync(client, "/");

        At(html, ">Add a book</a>").ShouldBeLessThan(At(html, "id=\"book-list\""));
        At(html, ">Import a book</a>").ShouldBeLessThan(At(html, "id=\"book-list\""));
        Regex.Count(html, "href=\"/add\"").ShouldBe(1);
        Regex.Count(html, "href=\"/import\"").ShouldBe(1);
        InkButtons(html).Count.ShouldBe(1);
    }

    // ---- The page of a book ----

    [Fact]
    public async Task ThePageOfAnExample_OpensOnItsCharacters_ThenTheBook_ThenTheNoteOfAnExample()
    {
        using var factory = WithAChatModel();
        var book = await PutExampleAsync(factory);
        using var client = NewClient(factory);
        await PongChatModelFactory.ChooseAChatModelAsync(factory);

        var html = await MainAsync(client, "/books/" + book.Id);

        At(html, "class=\"spoilers\"").ShouldBeLessThan(At(html, "id=\"cast\""));
        At(html, "id=\"cast\"").ShouldBeLessThan(At(html, "id=\"about\""));
        html.ShouldContain(">About the book</h2>");
        At(html, "id=\"about\"").ShouldBeLessThan(At(html, "France, 1640. A tragicomedy."));
        At(html, "France, 1640. A tragicomedy.").ShouldBeLessThan(At(html, "This book is an example, and is read only."));
        Regex.IsMatch(html, @"<button type=""submit"" class=""button button--small button--quiet"">Add to my library</button>").ShouldBeTrue();
        InkButtons(html).ShouldBeEmpty();
    }

    [Fact]
    public async Task EachCharacterOfTheCast_IsAHeading_WithAQuietChatButton_AndALinkToItsProfile()
    {
        using var factory = WithAChatModel();
        var book = await SeedAsync(factory);
        using var client = NewClient(factory);
        await PongChatModelFactory.ChooseAChatModelAsync(factory);

        var html = await MainAsync(client, "/books/" + book.Id);

        html.ShouldContain("<h3 class=\"cast__name\">Cyrano</h3>");
        html.ShouldContain("<h3 class=\"cast__name\">Roxane</h3>");
        Regex.IsMatch(html, $@"<a class=""button button--small button--quiet js-only"" href=""/books/{book.Id}/characters/1/chat"" aria-label=""Chat with Cyrano"">Chat</a>").ShouldBeTrue();
        Regex.IsMatch(html, $@"<a class=""cast__link"" href=""/books/{book.Id}/characters/1"" aria-label=""Profile of Cyrano"">Profile</a>").ShouldBeTrue();
        // The name, then the description, then what can be done: the order of a phone, and of a screen reader.
        At(html, ">Cyrano</h3>").ShouldBeLessThan(At(html, "A poet with a long nose."));
        At(html, "A poet with a long nose.").ShouldBeLessThan(At(html, "Chat with Cyrano"));
    }

    // ---- The sheet of a character ----

    [Fact]
    public async Task TheSheet_OffersTheChatUnderTheTitle_AndAgainQuietlyAtItsFoot()
    {
        using var factory = WithAChatModel();
        var book = await PutExampleAsync(factory);
        using var client = NewClient(factory);
        await PongChatModelFactory.ChooseAChatModelAsync(factory);

        var html = await MainAsync(client, $"/books/{book.Id}/characters/1");

        var chat = $"href=\"/books/{book.Id}/characters/1/chat\">Chat with Cyrano</a>";
        Regex.Count(html, Regex.Escape(chat)).ShouldBe(2);
        At(html, "class=\"spoilers\"").ShouldBeLessThan(At(html, chat));
        At(html, chat).ShouldBeLessThan(At(html, "A poet with a long nose."));
        At(html, "A poet with a long nose.").ShouldBeLessThan(At(html, "id=\"profile\""));
        html.ShouldContain($"<a class=\"button js-only\" {chat}");
        html.ShouldContain($"<a class=\"button button--quiet js-only\" {chat}");
        InkButtons(html).Count.ShouldBe(1);
    }

    // ---- With no model to chat ----

    [Theory]
    [InlineData("")]
    [InlineData("/characters/1")]
    public async Task WithNoModelToChat_OneNoteLeadsToTheSettings_InPlaceOfTheChatButtons(string sheet)
    {
        using var factory = NewFactory();
        var book = await SeedAsync(factory);
        using var client = NewClient(factory);

        var html = await MainAsync(client, "/books/" + book.Id + sheet);

        Regex.Count(html, "Chat is off").ShouldBe(1);
        html.ShouldContain("<a href=\"/settings\">Open the settings</a>");
        html.ShouldNotContain("/chat\"");
        At(html, "Chat is off").ShouldBeLessThan(At(html, "A poet with a long nose."));
        html.ShouldContain(sheet.Length == 0 ? "aria-label=\"Profile of Cyrano\"" : "id=\"profile\"");
    }

    [Fact]
    public async Task TheNewTexts_AreTranslated()
    {
        using var factory = WithAChatModel();
        await PutExampleAsync(factory);
        var book = Made("Un autre");
        using var client = NewClient(factory);

        var library = await MainAsync(client, "/", "fr");
        await factory.Services.GetRequiredService<IBookRepository>().SaveAsync(book, Token);
        var page = await MainAsync(client, "/books/" + book.Id, "fr");

        library.ShouldContain("Essayer un exemple");
        library.ShouldNotContain("Try an example");
        page.ShouldContain(">Profil</a>");
    }
}
