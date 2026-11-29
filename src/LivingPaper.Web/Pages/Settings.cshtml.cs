using LivingPaper.Application;
using LivingPaper.Domain;
using LivingPaper.Web.Localization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;

namespace LivingPaper.Web.Pages;

// The settings page (PAPER-111): which kept model analyzes books, chats and does vectorization, then the providers with
// their models, and connecting a new one. The models of a provider are searched on a page of their own (ProviderModel).
// Everything is a form or a link, so it works with no script. A key goes from a form to the server and never back: this
// model has no property that can carry one, and a form that is shown again is shown without it.
// A change that works goes back to the page (POST, redirect, GET), so reloading never repeats it; the short message of
// what was done travels in TempData.
public class SettingsModel(LlmSettingsService settings, IPassageIndex passages, ITextLocalizer texts) : PageModel
{
    private const string NoticeKey = "SettingsNotice";

    // The ids of the fields that connect a provider, in the order of the form.
    private static readonly string[] AddFields = ["add-name", "add-url", "add-key"];

    // What the user typed to connect a provider and was refused, to show it again. The key is not among them.
    public sealed record TypedProvider(string? Name, string? BaseUrl);

    public LlmSettingsView View { get; private set; } = new([], null, null, false, false);

    // Set when the settings file cannot be used: the page then shows this and nothing else.
    public string? FileProblem { get; private set; }

    public string? Notice { get; private set; }

    // The preset of the provider being added; null when the form is not shown.
    public ProviderPreset? Adding { get; private set; }

    public TypedProvider Typed { get; private set; } = new(null, null);

    // A sentence for the field that is wrong, by the id of the field.
    public IReadOnlyDictionary<string, string> FieldErrors { get; private set; } = new Dictionary<string, string>();

    // What the top of the page says when something is refused.
    public ErrorSummary? Summary { get; private set; }

    // The use whose list of models stays open: its choice was refused.
    public ModelUse? OpenUse { get; private set; }

    // The provider whose new key was refused: its form stays open.
    public string? KeyFormOf { get; private set; }

    // Why the passages of the books cannot be kept here, if they cannot: the choice for vectorization then has no effect.
    public PassageIndexProblem? PassageProblem => passages.Check();

    public static IReadOnlyList<ModelUse> Uses { get; } = [ModelUse.Analysis, ModelUse.Chat, ModelUse.Embedding];

    public static string NameOf(ModelUse use) => use switch { ModelUse.Analysis => "analysis", ModelUse.Chat => "chat", _ => "embedding" };

    public static string FieldId(string field) => field switch { "name" => "add-name", "baseUrl" => "add-url", _ => "add-key" };

    public LlmProviderSummary? Chosen(ModelUse use) =>
        View.Providers.FirstOrDefault(model => model.Id == ChosenId(use));

    // The kept models a use can take: those that fit it, and the one it has.
    public IReadOnlyList<LlmProviderSummary> Candidates(ModelUse use) =>
        [.. View.Providers.Where(model => model.Id == ChosenId(use) || ModelRequirements.Fits(model.Kind, model.Context, use))];

    public IReadOnlyList<LlmProviderSummary> ModelsOf(string accountId) => [.. View.Providers.Where(model => model.AccountId == accountId)];

    // The uses a kept model serves.
    public IReadOnlyList<ModelUse> UsesOf(string modelId) => [.. Uses.Where(use => ChosenId(use) == modelId)];

    public Task<IActionResult> OnGetAsync(string? add) => GuardAsync(async token =>
    {
        View = await settings.GetAsync(token);
        Notice = TempData[NoticeKey] as string;
        // With no provider yet, connecting one is what comes next.
        Adding = ProviderPresets.Find(add) ?? (View.Accounts.Count == 0 ? ProviderPresets.OpenRouter : null);
        if (Adding is not null)
        {
            Typed = new TypedProvider(null, Adding.BaseUrl);
        }

        return Page();
    });

    public Task<IActionResult> OnPostConnectAsync(string? preset, string? name, string? baseUrl, string? apiKey) => GuardAsync(async token =>
    {
        if (ProviderPresets.Find(preset) is not { } chosen)
        {
            return BadRequest();
        }

        View = await settings.GetAsync(token);
        // A known provider has its name and its address: only what its form asks for is read from it.
        var typedName = chosen.AsksName ? name : FreeName(chosen.Name);
        var address = chosen.AsksAddress ? baseUrl : chosen.BaseUrl;
        ConnectResult result;
        if (chosen.NeedsKey && string.IsNullOrWhiteSpace(apiKey))
        {
            result = new ConnectResult(null, [new FieldError("apiKey", LlmProviderErrors.Required)], null, null);
        }
        else
        {
            result = await settings.ConnectAsync(new LlmProviderDraft(typedName, address, apiKey, null), token);
        }

        if (result.Succeeded)
        {
            return Redirect(Url.Content($"~/settings/providers/{result.Provider!.Id}"));
        }

        Adding = chosen;
        Typed = new TypedProvider(name, address);
        RefuseConnection(chosen, result);
        return Page();
    });

    // One use at a time. An empty model is "none": that use is turned off. A model for vectorization is tried first.
    // The values are read from the form itself: model binding would turn an empty text into null, which here means "absent".
    public Task<IActionResult> OnPostSelectAsync() => GuardAsync(async token =>
    {
        var use = Uses.Cast<ModelUse?>().FirstOrDefault(candidate => NameOf(candidate!.Value) == Request.Form["use"].ToString());
        if (use is null || !Request.Form.TryGetValue("model", out var values))
        {
            return BadRequest();
        }

        var id = values.ToString() is { Length: > 0 } text ? text : null;
        View = await settings.GetAsync(token);
        var model = View.Providers.FirstOrDefault(candidate => candidate.Id == id);
        if (id is not null && model is null)
        {
            return BadRequest();
        }

        if (use == ModelUse.Embedding)
        {
            var test = await settings.SelectForEmbeddingAsync(id, token);
            if (test is null)
            {
                return BadRequest();
            }

            if (!test.Success)
            {
                OpenUse = use;
                var refusal = texts.Format(
                    "settings.choose.embeddingRefused", new { name = model!.DisplayName, reason = LlmPresenter.EmbeddingFailure(texts, test) });
                Summary = new ErrorSummary(texts["settings.summary.notChosen"], [refusal], "use-embedding");
                return Page();
            }
        }
        else if (!await (use == ModelUse.Analysis ? settings.SelectForAnalysisAsync(id, token) : settings.SelectForChatAsync(id, token)))
        {
            return BadRequest();
        }

        var useName = LlmPresenter.UseName(texts, use.Value);
        return Back(model is null
            ? texts.Format("settings.notice.none", new { use = useName.ToLowerInvariant() })
            : texts.Format("settings.notice.chosen", new { use = useName, name = model.DisplayName }));
    });

    public Task<IActionResult> OnPostDropAsync(string? model) => GuardAsync(async token =>
    {
        View = await settings.GetAsync(token);
        var dropped = View.Providers.FirstOrDefault(candidate => candidate.Id == model);
        if (dropped is null || !await settings.DropAsync(dropped.Id, token))
        {
            return NotFound();
        }

        var emptied = UsesOf(dropped.Id).Select(use => LlmPresenter.UseName(texts, use).ToLowerInvariant()).ToList();
        return Back(emptied.Count > 0
            ? texts.Format("settings.notice.droppedChosen", new { name = dropped.DisplayName, uses = string.Join(", ", emptied) })
            : texts.Format("settings.notice.dropped", new { name = dropped.DisplayName }));
    });

    public Task<IActionResult> OnPostKeyAsync(string? id, string? apiKey) => GuardAsync(async token =>
    {
        View = await settings.GetAsync(token);
        var account = View.Accounts.FirstOrDefault(candidate => candidate.Id == id);
        var result = account is null ? null : await settings.ReplaceKeyAsync(account.Id, apiKey, token);
        if (account is null || result is null)
        {
            return NotFound();
        }

        if (result.Succeeded)
        {
            return Back(texts.Format("settings.notice.keyReplaced", new { name = account.Name }));
        }

        var messages = result.Errors.Select(error => texts.Format(
            "form.error.item", new { field = texts["settings.add.apiKey"], message = LlmPresenter.FieldProblem(texts, error) })).ToList();
        if (result.Failure is { } failure)
        {
            messages.Add(LlmPresenter.Failure(texts, failure, result.HttpStatus));
        }

        KeyFormOf = account.Id;
        var field = $"key-{account.Id}";
        var fieldMessage = result.Errors.Count > 0 ? LlmPresenter.FieldProblem(texts, result.Errors[0]) : texts["settings.check.key"];
        FieldErrors = new Dictionary<string, string> { [field] = Prefixed(fieldMessage) };
        Summary = new ErrorSummary(texts["settings.summary.keyKept"], messages, field);
        return Page();
    });

    public Task<IActionResult> OnPostDeleteAsync(string? id) => GuardAsync(async token =>
    {
        var name = (await settings.GetAsync(token)).Accounts.FirstOrDefault(account => account.Id == id)?.Name;
        if (name is null || !await settings.DeleteProviderAsync(id!, token))
        {
            return NotFound();
        }

        return Back(texts.Format("settings.notice.deleted", new { name }));
    });

    private string? ChosenId(ModelUse use) => use switch
    {
        ModelUse.Analysis => View.AnalysisProviderId,
        ModelUse.Chat => View.ChatProviderId,
        _ => View.EmbeddingProviderId,
    };

    // "OpenRouter", then "OpenRouter 2": two providers cannot share a name.
    private string FreeName(string name)
    {
        var candidate = name;
        for (var number = 2; View.Accounts.Any(account => string.Equals(account.Name, candidate, StringComparison.OrdinalIgnoreCase)); number++)
        {
            candidate = $"{name} {number}";
        }

        return candidate;
    }

    // The errors beside their fields, and the summary at the top of the page. When the provider said no or did not answer,
    // the field at fault is marked, if it is on the page.
    private void RefuseConnection(ProviderPreset preset, ConnectResult result)
    {
        var fieldErrors = new Dictionary<string, string>(StringComparer.Ordinal);
        var messages = new List<string>();
        foreach (var error in result.Errors)
        {
            if (error.Code == LlmProviderErrors.TooMany)
            {
                messages.Add(texts.Format("settings.tooMany", new { max = LlmProviderLimits.MaxProviders }));
                continue;
            }

            var message = LlmPresenter.FieldProblem(texts, error);
            fieldErrors[FieldId(error.Field)] = Prefixed(message);
            messages.Add(texts.Format("form.error.item", new { field = LabelOf(error.Field), message }));
        }

        if (result.Failure is { } failure)
        {
            messages.Add(LlmPresenter.Failure(texts, failure, result.HttpStatus));
            var (field, check) = failure switch
            {
                ConnectionFailure.Unreachable or ConnectionFailure.InvalidResponse when preset.AsksAddress => ("baseUrl", "settings.check.address"),
                ConnectionFailure.KeyRefused => ("apiKey", "settings.check.key"),
                _ => (null, null),
            };
            if (field is not null)
            {
                fieldErrors.TryAdd(FieldId(field), Prefixed(texts[check!]));
            }
        }

        FieldErrors = fieldErrors;
        var first = AddFields.FirstOrDefault(fieldErrors.ContainsKey);
        Summary = new ErrorSummary(texts["settings.summary.notAdded"], messages, first);
    }

    private string LabelOf(string field) => field switch
    {
        "name" => texts["settings.add.name"],
        "baseUrl" => texts["settings.add.baseUrl"],
        _ => texts["settings.add.apiKey"],
    };

    private string Prefixed(string message) => texts.Format("settings.error.prefix", new { message });

    private RedirectResult Back(string notice)
    {
        TempData[NoticeKey] = notice;
        return Redirect(Url.Content("~/settings"));
    }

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
}
