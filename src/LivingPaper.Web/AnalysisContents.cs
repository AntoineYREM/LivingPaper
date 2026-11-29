using LivingPaper.Domain;

namespace LivingPaper.Web;

public enum AnalysisStep
{
    Reading,
    Meeting,
    Profiles,
    Story,
    Passages,
}

public enum ChapterState
{
    Waiting,
    Now,
    Done,
    Stopped,
}

// Total is 0 for a step that counts nothing.
public sealed record AnalysisChapter(AnalysisStep Step, ChapterState State, int Done = 0, int Total = 0);

// The steps of an analysis as the chapters of a table of contents (PAPER-104), read from what the book already counts:
// the parts are read, the characters are chosen, then their profiles and the story are written together, and last the
// passages are prepared when a model for vectorization is chosen.
public static class AnalysisContents
{
    // stopped: the analysis failed or was interrupted; what was at work is where it stopped.
    public static IReadOnlyList<AnalysisChapter> Of(Book book, bool stopped, bool withPassages)
    {
        ArgumentNullException.ThrowIfNull(book);

        // A book that waits its turn may still hold the counts of an earlier try: nothing of this one has started.
        var started = book.Status != BookStatus.Waiting;
        var read = started && book.PartsTotal > 0 && (book.PartsDone >= book.PartsTotal || book.ProfilesTotal > 0);
        var met = started && book.ProfilesTotal > 0;

        ChapterState AtWork(bool done, bool begun) =>
            !started || !begun ? ChapterState.Waiting
            : done ? ChapterState.Done
            : stopped ? ChapterState.Stopped
            : ChapterState.Now;

        AnalysisChapter Counted(AnalysisStep step, ChapterState state, int done, int total) =>
            state == ChapterState.Waiting ? new(step, state) : new(step, state, Math.Min(done, total), total);

        var chapters = new List<AnalysisChapter>
        {
            Counted(AnalysisStep.Reading, AtWork(read, begun: true), read ? book.PartsTotal : book.PartsDone, book.PartsTotal),
            new(AnalysisStep.Meeting, AtWork(met, read)),
            Counted(AnalysisStep.Profiles, AtWork(book.ProfilesDone >= book.ProfilesTotal, met), book.ProfilesDone, book.ProfilesTotal),
            new(AnalysisStep.Story, AtWork(book.StoryWritten, met)),
        };

        if (withPassages)
        {
            var indexing = started && book.IndexTotal > 0;
            chapters.Add(Counted(AnalysisStep.Passages, AtWork(book.IndexDone >= book.IndexTotal, indexing), book.IndexDone, book.IndexTotal));
        }

        return chapters;
    }
}
