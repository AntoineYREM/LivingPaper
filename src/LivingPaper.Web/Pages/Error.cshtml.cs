using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.RazorPages;

namespace LivingPaper.Web.Pages;

public enum ErrorKind
{
    // There is nothing at the address: a book that was deleted, a mistyped address.
    NotFound,

    // A form sent with a token that is no longer valid: nothing was done.
    ExpiredForm,

    // Anything else: a refused request, or an error nobody foresaw.
    Other,
}

// The page the server runs again for a request it cannot answer (see Program.cs), keeping the status of the answer. It
// answers a POST too, because a form can lead there, and has no form of its own to protect. It reads nothing of the request
// but its status and its address: the form that failed may not even be readable.
[IgnoreAntiforgeryToken]
public class ErrorModel : PageModel
{
    public ErrorKind Kind { get; private set; } = ErrorKind.Other;

    // The page the expired form was on.
    public string ReloadAddress { get; private set; } = "/";

    public void OnGet() => Describe();

    public void OnPost() => Describe();

    private void Describe()
    {
        if (HttpContext.Items.ContainsKey(ExpiredFormFilter.Mark))
        {
            Kind = ErrorKind.ExpiredForm;
            ReloadAddress = PageOfTheForm();
        }
        else if (RouteData.Values["status"] is string status && status == "404")
        {
            Kind = ErrorKind.NotFound;
        }
    }

    // The path the form was posted to, without its handler. The choice of the language posts to an address that shows
    // nothing by itself, and an address that starts with two slashes would lead to another site: both go to the library.
    private string PageOfTheForm()
    {
        var original = HttpContext.Features.Get<IStatusCodeReExecuteFeature>();
        var path = original?.OriginalPath;
        if (path is null || path.StartsWith("//", StringComparison.Ordinal) || path.Equals("/language", StringComparison.OrdinalIgnoreCase))
        {
            path = "/";
        }

        return original?.OriginalPathBase + path;
    }
}
