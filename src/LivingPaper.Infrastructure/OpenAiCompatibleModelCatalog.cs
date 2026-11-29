using System.Globalization;
using System.Net.Http.Headers;
using System.Text.Json;
using LivingPaper.Application;
using LivingPaper.Domain;

namespace LivingPaper.Infrastructure;

// Asks an OpenAI-compatible provider for its models: GET {baseUrl}/models, answer {"data":[{"id":"gpt-5"}, ...]}. Some say
// more of each model (name, context, price, what it gives out), under the names OpenRouter, Groq or Mistral use. A provider
// that says what its models give out (OpenRouter) lists its embedding models apart: {baseUrl}/embeddings/models is read too.
// The base URL is user input and this server calls it, as for the chat: http and https only, private addresses allowed on
// purpose (local models), no redirect followed (the key would go with it), a time limit, and a limit on what is read.
// A failure never carries the body of an HTTP error, the address or the key: only a kind and the HTTP status.
public sealed class OpenAiCompatibleModelCatalog : IModelCatalog, IDisposable
{
    // The most models kept: a gateway to hundreds of models still gives its whole list.
    public const int MaxModels = 2000;

    // OpenRouter's list is about 1 MB for some hundreds of models, with their descriptions; much bigger is not a list.
    private const int MaxBytes = 8 * 1024 * 1024;

    // A context or a price beyond these is not one.
    private const int MaxContext = 100_000_000;

    private const decimal MaxPrice = 1_000_000m;

    private static readonly string[] ContextNames = ["context_length", "context_window", "max_context_length"];

    private static readonly TimeSpan DefaultTimeout = TimeSpan.FromSeconds(30);

    private readonly SocketsHttpHandler _handler = new()
    {
        AllowAutoRedirect = false,
        ConnectTimeout = TimeSpan.FromSeconds(15),
        UseCookies = false,
        PooledConnectionLifetime = TimeSpan.FromMinutes(2),
    };

    private readonly TimeSpan _timeout;

    public OpenAiCompatibleModelCatalog(TimeSpan? timeout = null) => _timeout = timeout ?? DefaultTimeout;

    public async Task<ModelListResult> ListAsync(string baseUrl, string apiKey, CancellationToken cancellationToken)
    {
        if (!TryBuildAddress(baseUrl, "models", out var address) || (apiKey ?? string.Empty).Any(char.IsControl))
        {
            // The client refuses the address or the key. The validator normally stops this earlier; no detail, it could repeat them.
            return ModelListResult.Failed(ConnectionFailure.Unreachable);
        }

        var main = await ReadListAsync(address, apiKey, cancellationToken).ConfigureAwait(false);
        if (main.Failure is { } failure)
        {
            return ModelListResult.Failed(failure, main.HttpStatus);
        }

        var models = main.Entries.Where(entry => !entry.GivesNothingUsable).Select(entry => entry.Model).ToList();
        if (main.Entries.Any(entry => entry.SaysWhatItGives) && TryBuildAddress(baseUrl, "embeddings/models", out var second))
        {
            // A second list that cannot be read changes nothing: the first one proved the address and the key.
            var embeddings = await ReadListAsync(second, apiKey, cancellationToken).ConfigureAwait(false);
            var seen = models.Select(model => model.Id).ToHashSet(StringComparer.Ordinal);
            models.AddRange(embeddings.Entries
                .Where(entry => seen.Add(entry.Model.Id))
                .Select(entry => entry.Model with { Kind = ModelKind.Embedding }));
        }

        return models.Count == 0
            ? ModelListResult.Failed(ConnectionFailure.NoModelList)
            : ModelListResult.Found([.. models.Take(MaxModels)]);
    }

    public void Dispose() => _handler.Dispose();

    private async Task<Answer> ReadListAsync(Uri address, string? apiKey, CancellationToken cancellationToken)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        limit.CancelAfter(_timeout);
        using var client = new HttpClient(_handler, disposeHandler: false) { Timeout = Timeout.InfiniteTimeSpan };
        using var request = new HttpRequestMessage(HttpMethod.Get, address);
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
        if (!string.IsNullOrEmpty(apiKey))
        {
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", apiKey);
        }

        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, limit.Token).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode)
            {
                // The body is not read: an error page can echo the request, and so the key.
                return FailureOf((int)response.StatusCode);
            }

            await using var body = await response.Content.ReadAsStreamAsync(limit.Token).ConfigureAwait(false);
            return await ReadModelsAsync(body, limit.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            // The time limit, not the user giving up.
            return Answer.Failed(ConnectionFailure.Unreachable);
        }
        catch (Exception exception) when (exception is HttpRequestException or IOException)
        {
            return Answer.Failed(ConnectionFailure.Unreachable);
        }
    }

    private static Answer FailureOf(int status) => status switch
    {
        401 or 403 => Answer.Failed(ConnectionFailure.KeyRefused, status),
        404 or 405 or 501 => Answer.Failed(ConnectionFailure.NoModelList, status),
        _ => Answer.Failed(ConnectionFailure.ProviderError, status),
    };

    private static async Task<Answer> ReadModelsAsync(Stream body, CancellationToken cancellationToken)
    {
        var buffer = new MemoryStream();
        var chunk = new byte[16 * 1024];
        int read;
        while ((read = await body.ReadAsync(chunk, cancellationToken).ConfigureAwait(false)) > 0)
        {
            if (buffer.Length + read > MaxBytes)
            {
                return Answer.Failed(ConnectionFailure.NoModelList);
            }

            buffer.Write(chunk, 0, read);
        }

        var entries = Parse(buffer.ToArray());
        return entries.Count == 0 ? Answer.Failed(ConnectionFailure.NoModelList) : new Answer(entries, null, null);
    }

    private static List<Entry> Parse(byte[] json)
    {
        var entries = new List<Entry>();
        try
        {
            using var document = JsonDocument.Parse(json);
            if (document.RootElement.ValueKind != JsonValueKind.Object
                || !document.RootElement.TryGetProperty("data", out var data)
                || data.ValueKind != JsonValueKind.Array)
            {
                return entries;
            }

            var seen = new HashSet<string>(StringComparer.Ordinal);
            foreach (var element in data.EnumerateArray())
            {
                if (element.ValueKind == JsonValueKind.Object && ShortText(element, "id") is { } id && seen.Add(id))
                {
                    entries.Add(ToEntry(element, id));
                    if (entries.Count == MaxModels)
                    {
                        break;
                    }
                }
            }
        }
        catch (JsonException)
        {
            entries.Clear();
        }

        return entries;
    }

    private static Entry ToEntry(JsonElement element, string id)
    {
        var gives = Object(element, "architecture") is { } architecture
            && architecture.TryGetProperty("output_modalities", out var list)
            && list.ValueKind == JsonValueKind.Array
                ? list.EnumerateArray().Where(item => item.ValueKind == JsonValueKind.String).Select(item => item.GetString()).ToList()
                : null;
        var kind = gives is null ? ModelKind.Unknown
            : gives.Contains("embeddings") ? ModelKind.Embedding
            : gives.Contains("text") ? ModelKind.Chat
            : ModelKind.Unknown;
        var pricing = Object(element, "pricing");
        var name = ShortText(element, "name");
        var model = new CatalogModel(id)
        {
            Label = name == id ? null : name,
            Kind = kind,
            Context = ContextNames.Select(property => Context(element, property)).FirstOrDefault(context => context is not null),
            InputPrice = pricing is { } input ? PerMillion(input, "prompt") : null,
            OutputPrice = pricing is { } output ? PerMillion(output, "completion") : null,
        };
        // Images or sound only: nothing this application can use.
        return new Entry(model, gives is not null, gives is { Count: > 0 } && kind == ModelKind.Unknown);
    }

    private static string? ShortText(JsonElement element, string property) =>
        element.TryGetProperty(property, out var value)
        && value.ValueKind == JsonValueKind.String
        && value.GetString() is { Length: > 0 and <= LlmProviderLimits.Model } text
        && !text.Any(char.IsControl)
            ? text
            : null;

    private static JsonElement? Object(JsonElement element, string property) =>
        element.TryGetProperty(property, out var value) && value.ValueKind == JsonValueKind.Object ? value : null;

    private static int? Context(JsonElement element, string property) =>
        element.TryGetProperty(property, out var value)
        && value.ValueKind == JsonValueKind.Number
        && value.TryGetInt32(out var context)
        && context is > 0 and <= MaxContext
            ? context
            : null;

    // A price is given in dollars for one token, as text or as a number. A negative one means "it varies".
    private static decimal? PerMillion(JsonElement pricing, string property)
    {
        if (!pricing.TryGetProperty(property, out var value))
        {
            return null;
        }

        var text = value.ValueKind switch
        {
            JsonValueKind.String => value.GetString(),
            JsonValueKind.Number => value.GetRawText(),
            _ => null,
        };
        return decimal.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var perToken) && perToken >= 0 && perToken <= MaxPrice / 1_000_000m
            ? (perToken * 1_000_000m) / 1.000000000000m
            : null;
    }

    // The same rule as the chat client: absolute http or https URL; the path is added after the last segment.
    private static bool TryBuildAddress(string? baseUrl, string path, out Uri address)
    {
        address = null!;
        if (!Uri.TryCreate(baseUrl?.Trim(), UriKind.Absolute, out var uri)
            || uri.Scheme is not ("http" or "https")
            || string.IsNullOrEmpty(uri.Host))
        {
            return false;
        }

        var builder = new UriBuilder(uri);
        if (!builder.Path.EndsWith('/'))
        {
            builder.Path += "/";
        }

        address = new Uri(builder.Uri, path);
        return true;
    }

    private sealed record Entry(CatalogModel Model, bool SaysWhatItGives, bool GivesNothingUsable);

    private sealed record Answer(IReadOnlyList<Entry> Entries, ConnectionFailure? Failure, int? HttpStatus)
    {
        public static Answer Failed(ConnectionFailure failure, int? httpStatus = null) => new([], failure, httpStatus);
    }
}
