using System.Text.Json;
using LivingPaper.Application;
using LivingPaper.Domain;
using Microsoft.AspNetCore.Http;
using Shouldly;

namespace LivingPaper.Infrastructure.Tests;

// The list of models of an OpenAI-compatible provider (GET {baseUrl}/models), against a fake provider.
public sealed class OpenAiCompatibleModelCatalogTests : IAsyncLifetime
{
    private const string Key = "sk-catalog-secret-key";

    private FakeLlmServer _server = null!;
    private OpenAiCompatibleModelCatalog _catalog = null!;

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    public async ValueTask InitializeAsync()
    {
        _server = await FakeLlmServer.StartAsync();
        _catalog = new OpenAiCompatibleModelCatalog();
    }

    public async ValueTask DisposeAsync()
    {
        _catalog.Dispose();
        await _server.DisposeAsync();
    }

    private static Func<HttpContext, Task> Models(params string[] ids) => context =>
    {
        context.Response.ContentType = "application/json";
        return context.Response.WriteAsync(JsonSerializer.Serialize(new { @object = "list", data = ids.Select(id => new { id, @object = "model" }) }), context.RequestAborted);
    };

    [Fact]
    public async Task List_ReadsTheIdsOfTheModels_AndSendsTheKeyAsABearerToken()
    {
        _server.Handler = Models("gpt-5", "gpt-5-nano");

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Success.ShouldBeTrue();
        result.Models.ShouldBe([new CatalogModel("gpt-5"), new CatalogModel("gpt-5-nano")]);
        var request = _server.Requests.ShouldHaveSingleItem();
        request.Method.ShouldBe("GET");
        request.Path.ShouldBe("/v1/models");
        request.Authorization.ShouldBe("Bearer " + Key);
    }

    [Fact]
    public async Task List_SendsNoAuthorization_WhenThereIsNoKey_ForALocalServer()
    {
        _server.Handler = Models("llama3");

        var result = await _catalog.ListAsync(_server.BaseUrl + "/", string.Empty, Token);

        result.Models.ShouldBe([new CatalogModel("llama3")]);
        _server.Requests.ShouldHaveSingleItem().Authorization.ShouldBeEmpty();
    }

    [Fact]
    public async Task List_IgnoresEntriesWithoutAUsableId_AndRepeatedOnes()
    {
        _server.Handler = context =>
        {
            context.Response.ContentType = "application/json";
            return context.Response.WriteAsync("""{"data":[{"id":"a"},{"id":""},{"name":"no-id"},{"id":7},{"id":"a"},{"id":"bad\nid"},{"id":"b"}]}""", context.RequestAborted);
        };

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Models.ShouldBe([new CatalogModel("a"), new CatalogModel("b")]);
    }

    [Fact]
    public async Task List_KeepsAtMostTwoThousandModels()
    {
        OpenAiCompatibleModelCatalog.MaxModels.ShouldBe(2000);
        _server.Handler = Models([.. Enumerable.Range(0, 2500).Select(number => $"model-{number:D4}")]);

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Models.Count.ShouldBe(OpenAiCompatibleModelCatalog.MaxModels);
    }

    // ---- What a provider says of its models (PAPER-110) ----

    private static Task Json(HttpContext context, string body)
    {
        context.Response.ContentType = "application/json";
        return context.Response.WriteAsync(body, context.RequestAborted);
    }

    [Fact]
    public async Task List_ReadsTheNameTheContextAndThePrices_AsOpenRouterGivesThem()
    {
        _server.Handler = context => Json(context, """{"data":[{"id":"vendor/talk","name":"Vendor: Talk","context_length":128000,"pricing":{"prompt":"0.00000025","completion":"0.000002"},"architecture":{"output_modalities":["text"]}}]}""");

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Models[0].ShouldBe(new CatalogModel("vendor/talk") { Label = "Vendor: Talk", Kind = ModelKind.Chat, Context = 128000, InputPrice = 0.25m, OutputPrice = 2m });
    }

    [Fact]
    public async Task List_ReadsTheListOfEmbeddingModelsToo_WhenTheProviderSaysWhatItsModelsGiveOut()
    {
        _server.Handler = context => context.Request.Path == "/v1/embeddings/models"
            ? Json(context, """{"data":[{"id":"baai/bge-m3","context_length":8194,"pricing":{"prompt":"0.00000001","completion":"0"}},{"id":"vendor/talk"}]}""")
            : Json(context, """{"data":[{"id":"vendor/talk","architecture":{"output_modalities":["text"]}},{"id":"vendor/paint","architecture":{"output_modalities":["image"]}}]}""");

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Models.Select(model => (model.Id, model.Kind)).ShouldBe([("vendor/talk", ModelKind.Chat), ("baai/bge-m3", ModelKind.Embedding)]);
        result.Models[1].InputPrice.ShouldBe(0.01m);
        _server.Requests.Select(request => request.Path).ShouldBe(["/v1/models", "/v1/embeddings/models"]);
        _server.Requests.ShouldAllBe(request => request.Authorization == "Bearer " + Key);
    }

    [Theory]
    [InlineData(404, "")]
    [InlineData(500, "")]
    [InlineData(200, "not json")]
    public async Task List_KeepsTheFirstList_WhenTheOneOfEmbeddingModelsCannotBeRead(int status, string body)
    {
        _server.Handler = context => context.Request.Path == "/v1/embeddings/models"
            ? FakeReplies.Status(context, status, body)
            : Json(context, """{"data":[{"id":"vendor/talk","architecture":{"output_modalities":["text"]}}]}""");

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Success.ShouldBeTrue();
        result.Models.ShouldHaveSingleItem().Id.ShouldBe("vendor/talk");
    }

    [Theory]
    [InlineData("context_length")]
    [InlineData("context_window")]
    [InlineData("max_context_length")]
    public async Task List_ReadsTheContext_UnderTheNamesProvidersGiveIt(string name)
    {
        _server.Handler = context => Json(context, "{\"data\":[{\"id\":\"a\",\"" + name + "\":32000}]}");

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Models[0].Context.ShouldBe(32000);
        _server.Requests.ShouldHaveSingleItem(); // No second list is asked of a provider that does not say what its models give out.
    }

    // The list is input from outside: what makes no sense is left aside, the model stays.
    [Fact]
    public async Task List_IgnoresFactsThatMakeNoSense()
    {
        _server.Handler = context => Json(context, """{"data":[{"id":"a","name":"bad\u000aname","context_length":-5,"pricing":{"prompt":"-1","completion":"free"}},{"id":"b","name":42,"context_length":"many","pricing":"none","architecture":7},{"id":"c","context_length":99999999999,"pricing":{"prompt":"1e300"}}]}""");

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Models.ShouldBe([new CatalogModel("a"), new CatalogModel("b"), new CatalogModel("c")]);
    }

    [Theory]
    [InlineData(401, ConnectionFailure.KeyRefused)]
    [InlineData(403, ConnectionFailure.KeyRefused)]
    [InlineData(404, ConnectionFailure.NoModelList)]
    [InlineData(405, ConnectionFailure.NoModelList)]
    [InlineData(501, ConnectionFailure.NoModelList)]
    [InlineData(429, ConnectionFailure.ProviderError)]
    [InlineData(500, ConnectionFailure.ProviderError)]
    [InlineData(503, ConnectionFailure.ProviderError)]
    public async Task List_SortsTheHttpErrors_ByWhatTheUserCanDo(int status, ConnectionFailure expected)
    {
        _server.Handler = context => FakeReplies.Status(context, status, "{\"error\":\"echo " + Key + "\"}");

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Failure.ShouldBe(expected);
        result.HttpStatus.ShouldBe(status);
        result.Models.ShouldBeEmpty();
        result.ToString().ShouldNotContain(Key); // The body of an error can echo the key: it is never read.
    }

    [Theory]
    [InlineData("not json at all")]
    [InlineData("""{"data":"nope"}""")]
    [InlineData("""{"models":[{"id":"a"}]}""")]
    [InlineData("""{"data":[]}""")]
    [InlineData("[1,2,3]")]
    public async Task List_SaysThereIsNoList_WhenTheAnswerIsNotAListOfModels(string body)
    {
        _server.Handler = context =>
        {
            context.Response.ContentType = "application/json";
            return context.Response.WriteAsync(body, context.RequestAborted);
        };

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Failure.ShouldBe(ConnectionFailure.NoModelList);
    }

    [Fact]
    public async Task List_IsUnreachable_WhenNothingListensAtTheAddress()
    {
        var address = _server.BaseUrl;
        await _server.DisposeAsync();
        _server = await FakeLlmServer.StartAsync(); // So that DisposeAsync of the test has something to stop.

        var result = await _catalog.ListAsync(address, Key, Token);

        result.Failure.ShouldBe(ConnectionFailure.Unreachable);
    }

    [Fact]
    public async Task List_DoesNotFollowRedirects_SoTheKeyIsNeverSentElsewhere()
    {
        _server.Handler = context =>
        {
            context.Response.StatusCode = 307;
            context.Response.Headers.Location = "/elsewhere/v1/models";
            return Task.CompletedTask;
        };

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Failure.ShouldBe(ConnectionFailure.ProviderError);
        result.HttpStatus.ShouldBe(307);
        _server.Requests.ShouldHaveSingleItem();
    }

    [Theory]
    [InlineData("ftp://example.com/v1")]
    [InlineData("not a url")]
    [InlineData("")]
    public async Task List_RefusesAnAddressThatIsNotHttp(string baseUrl)
    {
        var result = await _catalog.ListAsync(baseUrl, Key, Token);

        result.Failure.ShouldBe(ConnectionFailure.Unreachable);
    }

    [Fact]
    public async Task List_RefusesAKeyWithAControlCharacter_InsteadOfBreakingTheHeader()
    {
        var result = await _catalog.ListAsync(_server.BaseUrl, "sk-bad\nkey", Token);

        result.Failure.ShouldBe(ConnectionFailure.Unreachable);
        _server.Requests.ShouldBeEmpty();
    }

    [Fact]
    public async Task List_GivesUp_WhenTheProviderDoesNotAnswerInTime()
    {
        using var catalog = new OpenAiCompatibleModelCatalog(timeout: TimeSpan.FromMilliseconds(300));
        _server.Handler = async context => await Task.Delay(TimeSpan.FromSeconds(10), context.RequestAborted);

        var result = await catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Failure.ShouldBe(ConnectionFailure.Unreachable);
    }

    [Fact]
    public async Task List_StopsReadingAnAnswerThatIsTooBig()
    {
        _server.Handler = async context =>
        {
            context.Response.ContentType = "application/json";
            await context.Response.WriteAsync("{\"data\":[{\"id\":\"a\"}],\"padding\":\"", context.RequestAborted);
            var chunk = new string('x', 64 * 1024);
            for (var count = 0; count < 160; count++)
            {
                await context.Response.WriteAsync(chunk, context.RequestAborted);
            }

            await context.Response.WriteAsync("\"}", context.RequestAborted);
        };

        var result = await _catalog.ListAsync(_server.BaseUrl, Key, Token);

        result.Failure.ShouldBe(ConnectionFailure.NoModelList);
    }
}
