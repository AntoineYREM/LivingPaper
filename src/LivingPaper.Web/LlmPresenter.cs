using System.Globalization;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;
using LivingPaper.Web.Localization;
using Microsoft.AspNetCore.Html;

namespace LivingPaper.Web;

// What the settings pages say of providers and models, in the words of the translation files.
public static class LlmPresenter
{
    public static string UseName(ITextLocalizer texts, ModelUse use)
    {
        ArgumentNullException.ThrowIfNull(texts);
        return use switch
        {
            ModelUse.Analysis => texts["settings.use.analysis"],
            ModelUse.Chat => texts["settings.use.chat"],
            _ => texts["settings.use.embedding"],
        };
    }

    // What a model of a list can do.
    public static string Abilities(ITextLocalizer texts, ModelKind kind, int? context)
    {
        ArgumentNullException.ThrowIfNull(texts);
        return kind switch
        {
            ModelKind.Embedding => texts["provider.model.embedding"],
            ModelKind.Chat => ModelRequirements.Fits(kind, context, ModelUse.Analysis)
                ? texts["provider.model.chatAndAnalysis"]
                : texts["provider.model.chatOnly"],
            _ => texts["provider.model.unknown"],
        };
    }

    public static string Context(ITextLocalizer texts, int? context)
    {
        ArgumentNullException.ThrowIfNull(texts);
        return context switch
        {
            null => texts["provider.context.none"],
            >= 1_000_000 => texts.Format("provider.context.millions", new { value = (context.Value / 1_000_000m).ToString("0.#", CultureInfo.InvariantCulture) }),
            >= 1_000 => texts.Format("provider.context.thousands", new { value = (context.Value / 1_000).ToString(CultureInfo.InvariantCulture) }),
            _ => texts.Format("provider.context.tokens", new { value = context.Value.ToString(CultureInfo.InvariantCulture) }),
        };
    }

    // Prices are in dollars for a million tokens, as providers give them.
    public static string Price(ITextLocalizer texts, ModelKind kind, decimal? input, decimal? output)
    {
        ArgumentNullException.ThrowIfNull(texts);
        if (input is null)
        {
            return texts["provider.price.none"];
        }

        if (input == 0 && (output ?? 0) == 0)
        {
            return texts["provider.price.free"];
        }

        return kind == ModelKind.Embedding || output is null
            ? texts.Format("provider.price.single", new { input = Money(input.Value) })
            : texts.Format("provider.price.both", new { input = Money(input.Value), output = Money(output.Value) });
    }

    // The text, encoded, with the words of the search marked.
    public static IHtmlContent Highlight(string text, string? query)
    {
        ArgumentNullException.ThrowIfNull(text);
        var words = (query ?? string.Empty).Split(' ', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (words.Length == 0)
        {
            return new HtmlString(HtmlEncoder.Default.Encode(text));
        }

        // Split on a captured pattern: the odd pieces are the words found. A time limit, since the words are typed by the user.
        var pieces = Regex.Split(
            text,
            "(" + string.Join('|', words.Select(Regex.Escape)) + ")",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant,
            TimeSpan.FromMilliseconds(100));
        var html = new StringBuilder();
        for (var index = 0; index < pieces.Length; index++)
        {
            var encoded = HtmlEncoder.Default.Encode(pieces[index]);
            html.Append(index % 2 == 1 ? $"<mark>{encoded}</mark>" : encoded);
        }

        return new HtmlString(html.ToString());
    }

    // Why a provider or a model was refused, or could not be reached.
    public static string Failure(ITextLocalizer texts, ConnectionFailure? failure, int? status, string? detail = null)
    {
        ArgumentNullException.ThrowIfNull(texts);
        return failure switch
        {
            ConnectionFailure.Unreachable => texts["settings.failure.unreachable"],
            ConnectionFailure.KeyRefused => texts.Format("settings.failure.keyRefused", new { status }),
            ConnectionFailure.ModelUnknown => texts.Format("settings.failure.modelUnknown", new { status }),
            ConnectionFailure.ProviderError => texts.Format("settings.failure.providerError", new { status }),
            ConnectionFailure.PromptFile => texts.Format("settings.failure.promptFile", new { detail }),
            ConnectionFailure.NoModelList => texts["settings.failure.noModelList"],
            _ => texts["settings.failure.invalidResponse"],
        };
    }

    // For an embedding model, a refusal that is not about the key (400, 404, or 501 with Ollama) means a model that cannot
    // vectorize: "try again later" would mislead.
    public static string EmbeddingFailure(ITextLocalizer texts, ConnectionTestResult result)
    {
        ArgumentNullException.ThrowIfNull(texts);
        ArgumentNullException.ThrowIfNull(result);
        return result.IsRefusal && result.Failure != ConnectionFailure.KeyRefused
            ? texts.Format("settings.failure.cannotVectorize", new { status = result.HttpStatus })
            : Failure(texts, result.Failure, result.HttpStatus, result.Detail);
    }

    public static string FieldProblem(ITextLocalizer texts, FieldError error)
    {
        ArgumentNullException.ThrowIfNull(texts);
        ArgumentNullException.ThrowIfNull(error);
        return error.Code switch
        {
            LlmProviderErrors.Required => texts["settings.error.required"],
            LlmProviderErrors.TooLong => texts.Format("settings.error.too_long", new { max = MaxLength(error.Field) }),
            LlmProviderErrors.InvalidCharacters => texts["settings.error.invalid_characters"],
            LlmProviderErrors.Taken => texts["settings.error.taken"],
            LlmProviderErrors.Scheme => texts["settings.error.scheme"],
            LlmProviderErrors.Credentials => texts["settings.error.credentials"],
            LlmProviderErrors.QueryOrFragment => texts["settings.error.query_or_fragment"],
            LlmProviderErrors.NotInList => texts["settings.error.not_in_list"],
            _ => texts["settings.error.invalid"],
        };
    }

    private static int MaxLength(string field) => field switch
    {
        "name" => LlmProviderLimits.Name,
        "baseUrl" => LlmProviderLimits.BaseUrl,
        "apiKey" => LlmProviderLimits.ApiKey,
        _ => LlmProviderLimits.Model,
    };

    // Two decimals, three for the very small prices of embedding models.
    private static string Money(decimal value) =>
        "$" + value.ToString(value is > 0 and < 0.01m ? "0.###" : "0.00", CultureInfo.InvariantCulture);
}
