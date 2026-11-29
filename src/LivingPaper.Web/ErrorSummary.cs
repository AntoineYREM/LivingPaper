namespace LivingPaper.Web;

// What the top of a page says when its form is refused (PAPER-37): a title, the sentences of what is wrong, and the id of
// the first field to correct, null when no field of the page is at fault.
public sealed record ErrorSummary(string Title, IReadOnlyList<string> Messages, string? FieldId);
