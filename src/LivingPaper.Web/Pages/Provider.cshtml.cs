using LivingPaper.Application;
using LivingPaper.Domain;
using LivingPaper.Web.Localization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;

namespace LivingPaper.Web.Pages;

// The page of a provider (PAPER-112): searching its models and keeping the ones the user likes. Everything is a form or a
// link, so it works with no script; wwwroot/js/provider.js makes the search instant and keeps the page where it is.
// A change that works goes back to the same search (POST, redirect, GET); what was done travels in TempData.
public class ProviderModel(LlmSettingsService settings, ITextLocalizer texts) : PageModel
{
    public const int PageSize = 30;

    private const int MaxQuery = 100;
    private const string NoticeKey = "ProviderNotice";
    private const string WarningKey = "ProviderWarning";

    public ProviderSummary Provider { get; private set; } = null!;

    // Why the list could not be had; NoModelList when the provider has none.
    public ConnectionFailure? ListFailure { get; private set; }

    public int? ListStatus { get; private set; }

    public ModelSearchResult Found { get; private set; } = new([], 0);

    // The models of this provider the user kept.
    public IReadOnlyList<LlmProviderSummary> Kept { get; private set; } = [];

    public string Query { get; private set; } = string.Empty;

    public ModelFilter Filter { get; private set; }

    public bool Free { get; private set; }

    // How many times PageSize models are shown.
    public int Show { get; private set; } = 1;

    public string? Notice { get; private set; }

    public string? Warning { get; private set; }

    public ErrorSummary? Summary { get; private set; }

    public string? ModelError { get; private set; }

    public string? TypedModel { get; private set; }

    public string FilterName => Filter switch { ModelFilter.Chat => "chat", ModelFilter.Embedding => "embedding", _ => "all" };

    public Task<IActionResult> OnGetAsync(string id, string? q, string? kind, bool free, int show) => GuardAsync(async token =>
    {
        Read(q, kind, free, show);
        Notice = TempData[NoticeKey] as string;
        Warning = TempData[WarningKey] as string;
        return await LoadAsync(id, token) ? Page() : NotFound();
    });

    public Task<IActionResult> OnPostKeepAsync(string id, string? model, string? q, string? kind, bool free, int show) => GuardAsync(async token =>
    {
        Read(q, kind, free, show);
        var result = await settings.KeepAsync(id, model, token);
        if (result is null)
        {
            return NotFound();
        }

        if (result.Succeeded)
        {
            await RememberKeptAsync(result, token);
            return Back(id);
        }

        if (!await LoadAsync(id, token))
        {
            return NotFound();
        }

        Refuse(result, fieldId: null);
        return Page();
    });

    // A model typed by hand, for a provider with no list.
    public Task<IActionResult> OnPostTypeAsync(string id, string? model) => GuardAsync(async token =>
    {
        var result = await settings.KeepTypedAsync(id, model, token);
        if (result is null)
        {
            return NotFound();
        }

        if (result.Succeeded)
        {
            await RememberKeptAsync(result, token);
            return Back(id);
        }

        if (!await LoadAsync(id, token))
        {
            return NotFound();
        }

        TypedModel = model;
        Refuse(result, "typed-model");
        return Page();
    });

    public Task<IActionResult> OnPostDropAsync(string id, string? kept, string? q, string? kind, bool free, int show) => GuardAsync(async token =>
    {
        Read(q, kind, free, show);
        var model = (await settings.GetAsync(token)).Providers.FirstOrDefault(candidate => candidate.Id == kept && candidate.AccountId == id);
        if (model is null || !await settings.DropAsync(model.Id, token))
        {
            return NotFound();
        }

        TempData[NoticeKey] = texts.Format("provider.notice.removed", new { name = model.DisplayName });
        return Back(id);
    });

    public Task<IActionResult> OnPostRefreshAsync(string id) => GuardAsync(async token =>
        await settings.GetModelsAsync(id, refresh: true, token) is null ? NotFound() : Back(id));

    // The address of this page with its search, and show changed when given.
    public string Address(int? show = null)
    {
        var values = new List<string>();
        if (Query.Length > 0)
        {
            values.Add("q=" + Uri.EscapeDataString(Query));
        }

        if (Filter != ModelFilter.All)
        {
            values.Add("kind=" + FilterName);
        }

        if (Free)
        {
            values.Add("free=true");
        }

        if ((show ?? Show) > 1)
        {
            values.Add("show=" + (show ?? Show));
        }

        return Url.Content($"~/settings/providers/{Provider.Id}") + (values.Count > 0 ? "?" + string.Join('&', values) : string.Empty);
    }

    private void Read(string? q, string? kind, bool free, int show)
    {
        var query = (q ?? string.Empty).Trim();
        Query = query.Length > MaxQuery ? query[..MaxQuery] : query;
        Filter = kind switch { "chat" => ModelFilter.Chat, "embedding" => ModelFilter.Embedding, _ => ModelFilter.All };
        Free = free;
        Show = Math.Clamp(show, 1, 100);
    }

    private async Task<bool> LoadAsync(string id, CancellationToken token)
    {
        if (await settings.GetModelsAsync(id, refresh: false, token) is not { } listing)
        {
            return false;
        }

        Provider = listing.Provider;
        ListFailure = listing.Failure;
        ListStatus = listing.HttpStatus;
        Kept = [.. (await settings.GetAsync(token)).Providers.Where(model => model.AccountId == id)];
        Found = ModelSearch.Find(listing.Models, [.. Kept.Select(model => model.Model)], Query, Filter, Free);
        return true;
    }

    // What the page says once a model is kept: what it was chosen for, or why it was not for vectorization.
    private async Task RememberKeptAsync(KeepResult result, CancellationToken token)
    {
        var kept = result.Kept!;
        var view = await settings.GetAsync(token);
        var uses = new List<string>();
        foreach (var (use, chosen) in new[] { (ModelUse.Analysis, view.AnalysisProviderId), (ModelUse.Chat, view.ChatProviderId), (ModelUse.Embedding, view.EmbeddingProviderId) })
        {
            if (chosen == kept.Id)
            {
                uses.Add(LlmPresenter.UseName(texts, use).ToLowerInvariant());
            }
        }

        TempData[NoticeKey] = uses.Count > 0
            ? texts.Format("provider.notice.keptAndChosen", new { name = kept.DisplayName, uses = string.Join(", ", uses) })
            : texts.Format("provider.notice.kept", new { name = kept.DisplayName });
        if (result.Connection is { Success: false } refusal)
        {
            TempData[WarningKey] = texts.Format(
                "settings.choose.embeddingRefused", new { name = kept.DisplayName, reason = LlmPresenter.EmbeddingFailure(texts, refusal) });
        }
    }

    private void Refuse(KeepResult result, string? fieldId)
    {
        var messages = new List<string>();
        foreach (var error in result.Errors)
        {
            if (error.Code == LlmProviderErrors.TooMany)
            {
                messages.Add(texts.Format("settings.tooManyModels", new { max = LlmProviderLimits.MaxModels }));
            }
            else
            {
                var problem = LlmPresenter.FieldProblem(texts, error);
                ModelError = texts.Format("settings.error.prefix", new { message = problem });
                messages.Add(texts.Format("form.error.item", new { field = texts["settings.add.model"], message = problem }));
            }
        }

        if (result.Connection is { Success: false } connection)
        {
            messages.Add(LlmPresenter.Failure(texts, connection.Failure, connection.HttpStatus, connection.Detail));
            if (fieldId is not null && connection.Failure == ConnectionFailure.ModelUnknown)
            {
                ModelError = texts.Format("settings.error.prefix", new { message = texts["settings.check.model"] });
            }
        }

        Summary = new ErrorSummary(texts["provider.summary.notKept"], messages, ModelError is null ? null : fieldId);
    }

    private RedirectResult Back(string id)
    {
        Provider ??= new ProviderSummary(id, string.Empty, string.Empty, false, false);
        return Redirect(Address());
    }

    private async Task<IActionResult> GuardAsync(Func<CancellationToken, Task<IActionResult>> handler)
    {
        try
        {
            return await handler(HttpContext.RequestAborted);
        }
        catch (SettingsFileException)
        {
            // The settings page says what is wrong with the file; this page does not repeat it.
            return Redirect(Url.Content("~/settings"));
        }
    }
}
