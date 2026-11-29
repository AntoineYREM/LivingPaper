using System.Net;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// PAPER-102: the page "Add a book" says what happens to the book before it is sent, and what "Replace" deletes.
public class AddBookConsequencesTests
{
    private const string Sent = "The text of the book is sent to your analysis model, <em>gpt-5-nano (My reader)</em>. The analysis takes several minutes and uses tokens on your account.";

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private static LivingPaperFactory NewFactory() => LivingPaperFactory.With(configureServices: services =>
    {
        services.AddSingleton<IAnalysisScheduler>(new RecordingScheduler());
        services.AddSingleton<IChatModelFactory>(new PongChatModelFactory());
    });

    private static async Task<string> PageAsync(LivingPaperFactory factory, string? language = null)
    {
        using var client = factory.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false });
        using var request = new HttpRequestMessage(HttpMethod.Get, "/add");
        if (language is not null)
        {
            request.Headers.TryAddWithoutValidation("Accept-Language", language);
        }

        using var response = await client.SendAsync(request, Token);
        // The entities are read but for the markup of the page, which the tests look at.
        return WebUtility.HtmlDecode(await response.Content.ReadAsStringAsync(Token));
    }

    private static async Task AddModelAsync(LivingPaperFactory factory, string name) =>
        (await factory.Services.GetRequiredService<LlmSettingsService>().AddAsync(new LlmProviderDraft(name, "https://api.openai.com/v1", "sk-add-page-key", "gpt-5-nano"), Token)).Succeeded.ShouldBeTrue();

    [Fact]
    public async Task BeforeTheButton_ANoteNamesTheModelThatWillReceiveTheText()
    {
        using var factory = NewFactory();
        await AddModelAsync(factory, "My reader");

        var html = await PageAsync(factory);

        html.ShouldContain("<strong class=\"alert__title\">Before you add it</strong>");
        html.ShouldContain(Sent);
        var note = html.IndexOf("Before you add it", StringComparison.Ordinal);
        note.ShouldBeGreaterThan(html.IndexOf("id=\"book-replace\"", StringComparison.Ordinal));
        note.ShouldBeLessThan(html.IndexOf(">Add the book</button>", StringComparison.Ordinal));
        html.ShouldNotContain("Analysis is off");
        html.ShouldNotContain("sk-add-page-key");
    }

    [Fact]
    public async Task WhenAnalysisIsOff_TheWarningIsShownInstead_AndNoModelIsNamed()
    {
        using var factory = NewFactory();

        var html = await PageAsync(factory);

        html.ShouldContain("Analysis is off");
        html.ShouldNotContain("Before you add it");
    }

    [Fact]
    public async Task WithNoModelForVectorization_NothingIsSaidOfIt()
    {
        using var factory = NewFactory();
        await AddModelAsync(factory, "My reader");
        var settings = factory.Services.GetRequiredService<LlmSettingsService>();
        await settings.SelectForEmbeddingAsync(null, Token);

        (await PageAsync(factory)).ShouldNotContain("model for vectorization");
    }

    // The passages of the book go to it too: saying only the analysis model would not be the whole truth.
    [Fact]
    public async Task WithAModelForVectorization_TheNoteSaysTheTextGoesToItToo()
    {
        using var factory = LivingPaperFactory.With(configureServices: services =>
        {
            services.AddSingleton<IAnalysisScheduler>(new RecordingScheduler());
            services.AddSingleton<IChatModelFactory>(new PongChatModelFactory());
            services.AddSingleton<IEmbeddingModelFactory>(new OneVectorFactory());
        });
        await AddModelAsync(factory, "My reader");
        await AddModelAsync(factory, "My vectors");
        var settings = factory.Services.GetRequiredService<LlmSettingsService>();
        var vectors = (await settings.GetAsync(Token)).Providers.Single(provider => provider.Name == "My vectors");
        await settings.SelectForEmbeddingAsync(vectors.Id, Token);

        var html = await PageAsync(factory);

        html.ShouldContain("It is also sent to your model for vectorization, <em>gpt-5-nano (My vectors)</em>.");
    }

    // PAPER-105: the introduction says what is kept of the text, and it is not the same with a model for vectorization.
    [Fact]
    public async Task WithNoModelForVectorization_TheLeadSaysTheTextIsKeptOnlyUntilTheAnalysisEnds()
    {
        using var factory = NewFactory();
        await AddModelAsync(factory, "My reader");
        await factory.Services.GetRequiredService<LlmSettingsService>().SelectForEmbeddingAsync(null, Token);

        var html = await PageAsync(factory);

        html.ShouldContain("Its text is kept only until its analysis is finished.");
        html.ShouldNotContain("cut into passages");
    }

    // Analysis on or off: the model for vectorization is chosen, so the passages will be kept.
    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task WithAModelForVectorization_TheLeadSaysPassagesOfTheTextAreKept(bool analysisOn)
    {
        using var factory = LivingPaperFactory.With(configureServices: services =>
        {
            services.AddSingleton<IAnalysisScheduler>(new RecordingScheduler());
            services.AddSingleton<IChatModelFactory>(new PongChatModelFactory());
            services.AddSingleton<IEmbeddingModelFactory>(new OneVectorFactory());
        });
        await AddModelAsync(factory, "My reader");
        await AddModelAsync(factory, "My vectors");
        var settings = factory.Services.GetRequiredService<LlmSettingsService>();
        var vectors = (await settings.GetAsync(Token)).Providers.Single(provider => provider.Name == "My vectors");
        await settings.SelectForEmbeddingAsync(vectors.Id, Token);
        if (!analysisOn)
        {
            await settings.SelectForAnalysisAsync(null, Token);
        }

        var html = await PageAsync(factory);

        html.ShouldContain("Its text is kept with the book, cut into passages, and goes into its export.");
        html.ShouldNotContain("kept only until");
    }

    [Fact]
    public async Task TheHintOfReplace_SaysEverythingThatIsDeleted_AndWhen()
    {
        using var factory = NewFactory();

        var html = await PageAsync(factory);

        Regex.IsMatch(html, @"<p class=""field__hint"" id=""book-replace-hint"">Tick it to delete that book, its analysis and the profiles you edited, as soon as the new file is accepted, even if its analysis then fails\.</p>").ShouldBeTrue();
    }

    [Fact]
    public async Task TheTexts_AreTranslated()
    {
        using var factory = NewFactory();
        await AddModelAsync(factory, "My reader");

        var html = await PageAsync(factory, "fr");

        html.ShouldContain("Avant de l’ajouter");
        html.ShouldContain("<em>gpt-5-nano (My reader)</em>");
        html.ShouldContain("les fiches que vous avez modifiées");
        html.ShouldNotContain("Before you add it");
    }

    internal sealed class OneVectorFactory : IEmbeddingModelFactory
    {
        public IEmbeddingModel Create(LlmProvider provider, bool retryPassingFailures = true) => new Model();

        private sealed class Model : IEmbeddingModel
        {
            public Task<IReadOnlyList<float[]>> EmbedAsync(IReadOnlyList<string> texts, ChatUsageMeter? usage, CancellationToken cancellationToken) =>
                Task.FromResult<IReadOnlyList<float[]>>([.. texts.Select(_ => Vector())]);

            private static float[] Vector() => [1f, 0f];
        }
    }
}
