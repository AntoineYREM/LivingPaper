using LivingPaper.Application;
using LivingPaper.Domain;
using LivingPaper.Web.Localization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;

namespace LivingPaper.Web.Pages;

// The settings page (PAPER-5): the language models, adding one, deleting one, and which one analyzes books, which one
// chats and, optionally, which one does vectorization. A model is added in two steps (PAPER-26): the user types the name, the address and the key and asks for the models
// of the provider (which proves that the key works); the server keeps that draft, key included, and the user chooses a
// model in the list and saves it. A key goes from the form to the server and never back: this model has no property that
// can carry one, the draft is shown by its identifier, and a form that is shown again is shown without it.
// A change that works goes back to the page (POST, redirect, GET), so reloading never repeats it; the short message of
// what was done travels in TempData.
public class SettingsModel(LlmSettingsService settings, IPassageIndex passages, ITextLocalizer texts) : PageModel
{
    private const string NoticeKind = "Notice";
    private const string NoticeName = "NoticeName";

    // The parts of the page, one tab each (PAPER-103).
    public const string ChooseTab = "choose";
    public const string ModelsTab = "models";
    public const string AddTab = "add";

    // The tab the address asks for, or the one where what was just done is shown.
    private string? _tab;

    // A model being added keeps its tab. Else the tab asked for, or else what comes next: choosing, once there is a model.
    public string Tab =>
        Draft is not null || DraftExpired ? AddTab
        : _tab is ChooseTab or ModelsTab or AddTab ? _tab
        : View.Providers.Count > 0 ? ChooseTab
        : AddTab;

    // What the user typed in the form that was refused, to show it again. The key is not among them.
    public sealed record TypedModel(string? Name, string? BaseUrl, string? Model);

    public LlmSettingsView View { get; private set; } = new([], null, null, false, false);

    // Set when the settings file cannot be used: the page then shows this and nothing else.
    public string? FileProblem { get; private set; }

    public string? Notice { get; private set; }

    // A sentence for the field that is wrong, by form field ("name", "baseUrl", "apiKey", "model", "embedding").
    public IReadOnlyDictionary<string, string> FieldErrors { get; private set; } = new Dictionary<string, string>();

    // What the top of the page says when a model, or the choice of one, is refused.
    public ErrorSummary? Summary { get; private set; }

    // Why the passages of the books cannot be kept here, if they cannot: the choice for vectorization then has no effect.
    public PassageIndexProblem? PassageProblem => passages.Check();

    public bool FormRefused { get; private set; }

    public TypedModel Typed { get; private set; } = new(null, null, null);

    // The second step: the provider that was asked for its models, to choose one. Null for the first step.
    public PendingProviderView? Draft { get; private set; }

    // The address carried an identifier of a draft that is gone (15 minutes, or the application restarted).
    public bool DraftExpired { get; private set; }

    public Task<IActionResult> OnGetAsync(string? draft, string? tab) => GuardAsync(async token =>
    {
        _tab = tab;
        View = await settings.GetAsync(token);
        Notice = TakeNotice();
        if (draft is not null)
        {
            Draft = settings.GetPending(draft);
            DraftExpired = Draft is null;
        }

        return Page();
    });

    // Step 1: the provider is asked for its models. On success the page is shown again, by redirection, with the draft.
    public Task<IActionResult> OnPostModelsAsync(string? name, string? baseUrl, string? apiKey) => GuardAsync(async token =>
    {
        var result = await settings.FetchModelsAsync(new LlmProviderDraft(name, baseUrl, apiKey, null), token);
        if (result.Succeeded)
        {
            return RedirectToPage(new { draft = result.Pending!.Id });
        }

        _tab = AddTab;
        View = await settings.GetAsync(token);
        FormRefused = true;
        Typed = new TypedModel(name, baseUrl, null);
        ShowErrors(result.Errors, result.Failure is { } failure ? ConnectionTestResult.Failed(failure, result.HttpStatus) : null);
        return Page();
    });

    // Step 2: the chosen model is saved. A refused choice shows the second step again, so the user can choose again.
    public Task<IActionResult> OnPostAddAsync(string? draft, string? model) => GuardAsync(async token =>
    {
        var result = await settings.AddFetchedAsync(draft, model, token);
        if (result is null)
        {
            View = await settings.GetAsync(token);
            DraftExpired = true;
            return Page();
        }

        if (result.Succeeded)
        {
            return RedirectWithNotice("added", result.Added!.Name);
        }

        _tab = AddTab;
        View = await settings.GetAsync(token);
        Draft = settings.GetPending(draft);
        ShowErrors(result.Errors, result.Connection is { Success: false } connection ? connection : null);
        return Page();
    });

    public Task<IActionResult> OnPostDeleteAsync(string? id) => GuardAsync(async token =>
    {
        var name = (await settings.GetAsync(token)).Providers.FirstOrDefault(provider => provider.Id == id)?.Name;
        if (name is null || !await settings.DeleteAsync(id!, token))
        {
            return NotFound();
        }

        return RedirectWithNotice("deleted", name, ModelsTab);
    });

    // An empty choice is "none": that use is turned off. A choice that is no model of the list changes nothing.
    // The values are read from the form itself: model binding would turn an empty text into null, which here means "absent".
    // A model for vectorization that cannot vectorize is refused alone: the two other choices are saved.
    public Task<IActionResult> OnPostSelectAsync() => GuardAsync(async token =>
    {
        var providers = (await settings.GetAsync(token)).Providers;
        string? Chosen(string field) => Request.Form.TryGetValue(field, out var values) ? values.ToString() : null;
        bool IsAChoice(string? id) => id is not null && (id.Length == 0 || providers.Any(provider => provider.Id == id));

        var (analysis, chat, embedding) = (Chosen("analysis"), Chosen("chat"), Chosen("embedding"));
        if (!IsAChoice(analysis) || !IsAChoice(chat) || !IsAChoice(embedding))
        {
            return BadRequest();
        }

        await settings.SelectForAnalysisAsync(analysis!.Length > 0 ? analysis : null, token);
        await settings.SelectForChatAsync(chat!.Length > 0 ? chat : null, token);
        var vectorization = await settings.SelectForEmbeddingAsync(embedding!.Length > 0 ? embedding : null, token);
        if (vectorization is { Success: false })
        {
            _tab = ChooseTab;
            View = await settings.GetAsync(token);
            var name = providers.First(provider => provider.Id == embedding).Name;
            var refusal = texts.Format("settings.choose.embeddingRefused", new { name, reason = DescribeEmbeddingFailure(vectorization) });
            FieldErrors = new Dictionary<string, string> { ["embedding"] = Prefixed(texts["settings.check.embedding"]) };
            Summary = new ErrorSummary(texts["settings.summary.notChosen"], [refusal], FieldId("embedding"));
            return Page();
        }

        return RedirectWithNotice("saved", string.Empty);
    });

    // Runs a handler; an unusable settings file becomes a page that says so (the file is never touched).
    private async Task<IActionResult> GuardAsync(Func<CancellationToken, Task<IActionResult>> handler)
    {
        try
        {
            return await handler(HttpContext.RequestAborted);
        }
        catch (SettingsFileException exception)
        {
            FileProblem = texts.Format("settings.file.broken", new { file = exception.FileName, problem = exception.Problem });
            Response.StatusCode = StatusCodes.Status500InternalServerError;
            return Page();
        }
    }

    // The fields of the forms that add a model, in the order they are read.
    private static readonly string[] AddFields = ["name", "baseUrl", "apiKey", "model"];

    // A refused model: the errors beside their fields, and the summary at the top of the page. failure: the provider said no
    // or did not answer. The field at fault is then marked, if it is on the page: the second step only holds the model.
    private void ShowErrors(IReadOnlyList<FieldError> errors, ConnectionTestResult? failure)
    {
        var fieldErrors = new Dictionary<string, string>(StringComparer.Ordinal);
        var messages = new List<string>();
        foreach (var error in errors.Where(error => error.Field.Length == 0))
        {
            messages.Add(texts.Format("settings.tooMany", new { max = LlmProviderLimits.MaxProviders }));
        }

        foreach (var error in errors.Where(error => error.Field.Length > 0).OrderBy(error => Array.IndexOf(AddFields, error.Field)))
        {
            var message = DescribeFieldError(error);
            fieldErrors[error.Field] = Prefixed(message);
            messages.Add(texts.Format("form.error.item", new { field = LabelOf(error.Field), message }));
        }

        if (failure is not null)
        {
            messages.Add(DescribeFailure(failure));
            var (field, check) = failure.Failure switch
            {
                ConnectionFailure.Unreachable or ConnectionFailure.InvalidResponse => ("baseUrl", "settings.check.address"),
                ConnectionFailure.KeyRefused => ("apiKey", "settings.check.key"),
                ConnectionFailure.ModelUnknown => ("model", "settings.check.model"),
                _ => (null, null),
            };
            var onThePage = field is not null && (field == "model") == (Draft is not null);
            if (onThePage)
            {
                fieldErrors.TryAdd(field!, Prefixed(texts[check!]));
            }
        }

        FieldErrors = fieldErrors;
        if (messages.Count > 0)
        {
            var first = AddFields.FirstOrDefault(fieldErrors.ContainsKey);
            Summary = new ErrorSummary(texts["settings.summary.notAdded"], messages, first is null ? null : FieldId(first));
        }
    }

    private static string FieldId(string field) => field switch
    {
        "name" => "llm-name",
        "baseUrl" => "llm-base-url",
        "apiKey" => "llm-api-key",
        "embedding" => "llm-embedding",
        _ => "llm-model",
    };

    private string LabelOf(string field) => field switch
    {
        "name" => texts["settings.add.name"],
        "baseUrl" => texts["settings.add.baseUrl"],
        "apiKey" => texts["settings.add.apiKey"],
        _ => texts["settings.add.model"],
    };

    private string Prefixed(string message) => texts.Format("settings.error.prefix", new { message });

    // tab: where the page comes back to; null lets it choose.
    private RedirectToPageResult RedirectWithNotice(string kind, string name, string? tab = null)
    {
        TempData[NoticeKind] = kind;
        TempData[NoticeName] = name;
        return RedirectToPage(new { tab });
    }

    private string? TakeNotice()
    {
        var kind = TempData[NoticeKind] as string;
        var name = TempData[NoticeName] as string ?? string.Empty;
        return kind switch
        {
            "added" => texts.Format("settings.notice.added", new { name }),
            "deleted" => texts.Format("settings.notice.deleted", new { name }),
            "saved" => texts["settings.notice.saved"],
            _ => null,
        };
    }

    private string DescribeFieldError(FieldError error) =>
        error.Code switch
        {
            LlmProviderErrors.Required => texts["settings.error.required"],
            LlmProviderErrors.TooLong => texts.Format("settings.error.too_long", new { max = MaxLength(error.Field) }),
            LlmProviderErrors.InvalidCharacters => texts["settings.error.invalid_characters"],
            LlmProviderErrors.Taken => texts["settings.error.taken"],
            LlmProviderErrors.Invalid => texts["settings.error.invalid"],
            LlmProviderErrors.Scheme => texts["settings.error.scheme"],
            LlmProviderErrors.Credentials => texts["settings.error.credentials"],
            LlmProviderErrors.QueryOrFragment => texts["settings.error.query_or_fragment"],
            LlmProviderErrors.NotInList => texts["settings.error.not_in_list"],
            _ => texts["settings.error.invalid"],
        };

    private static int MaxLength(string field) => field switch
    {
        "name" => LlmProviderLimits.Name,
        "baseUrl" => LlmProviderLimits.BaseUrl,
        "apiKey" => LlmProviderLimits.ApiKey,
        _ => LlmProviderLimits.Model,
    };

    // For an embedding model, a refusal that is not about the key (400, 404, or 501 with Ollama) means a model that cannot
    // vectorize: "try again later" would mislead.
    private string DescribeEmbeddingFailure(ConnectionTestResult result) =>
        result.IsRefusal && result.Failure != ConnectionFailure.KeyRefused
            ? texts.Format("settings.failure.cannotVectorize", new { status = result.HttpStatus })
            : DescribeFailure(result);

    private string DescribeFailure(ConnectionTestResult result) => result.Failure switch
    {
        ConnectionFailure.Unreachable => texts["settings.failure.unreachable"],
        ConnectionFailure.KeyRefused => texts.Format("settings.failure.keyRefused", new { status = result.HttpStatus }),
        ConnectionFailure.ModelUnknown => texts.Format("settings.failure.modelUnknown", new { status = result.HttpStatus }),
        ConnectionFailure.ProviderError => texts.Format("settings.failure.providerError", new { status = result.HttpStatus }),
        ConnectionFailure.PromptFile => texts.Format("settings.failure.promptFile", new { detail = result.Detail }),
        ConnectionFailure.NoModelList => texts["settings.failure.noModelList"],
        _ => texts["settings.failure.invalidResponse"],
    };
}
