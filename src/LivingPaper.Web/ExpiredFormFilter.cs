using Microsoft.AspNetCore.Mvc.Core.Infrastructure;
using Microsoft.AspNetCore.Mvc.Filters;

namespace LivingPaper.Web;

// A form refused because its antiforgery token is missing or no longer valid is a bare 400, like any refused request. This
// filter remembers which it was, so the error page can say that the form had expired (PAPER-37).
public sealed class ExpiredFormFilter : IAlwaysRunResultFilter
{
    // The key of HttpContext.Items, which the second run of the pipeline (the error page) still sees.
    public const string Mark = "LivingPaper.ExpiredForm";

    public void OnResultExecuting(ResultExecutingContext context)
    {
        ArgumentNullException.ThrowIfNull(context);
        if (context.Result is IAntiforgeryValidationFailedResult)
        {
            context.HttpContext.Items[Mark] = true;
        }
    }

    public void OnResultExecuted(ResultExecutedContext context)
    {
    }
}
