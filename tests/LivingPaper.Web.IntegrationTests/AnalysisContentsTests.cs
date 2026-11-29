using LivingPaper.Domain;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// PAPER-104: where each step of an analysis is, read from what the book already counts.
public class AnalysisContentsTests
{
    private static Book Running(Action<Book>? shape = null)
    {
        var book = new Book(BookId.New(), "Madame Bovary", "bovary.epub", DateTimeOffset.UtcNow) { Status = BookStatus.Running };
        shape?.Invoke(book);
        return book;
    }

    // A word per chapter: waiting, now, done or stopped, with its count when it has one.
    private static string[] Read(Book book, bool stopped = false, bool withPassages = false) =>
    [
        .. AnalysisContents.Of(book, stopped, withPassages).Select(chapter =>
            chapter.State.ToString().ToLowerInvariant() + (chapter.Total > 0 ? $" {chapter.Done}/{chapter.Total}" : string.Empty)),
    ];

    [Fact]
    public void TheChapters_AreFour_AndAFifthWhenThePassagesAreKept()
    {
        AnalysisContents.Of(Running(), stopped: false, withPassages: false).Select(chapter => chapter.Step)
            .ShouldBe([AnalysisStep.Reading, AnalysisStep.Meeting, AnalysisStep.Profiles, AnalysisStep.Story]);
        AnalysisContents.Of(Running(), stopped: false, withPassages: true).Select(chapter => chapter.Step)
            .ShouldBe([AnalysisStep.Reading, AnalysisStep.Meeting, AnalysisStep.Profiles, AnalysisStep.Story, AnalysisStep.Passages]);
    }

    [Fact]
    public void ABookThatWaitsItsTurn_HasNothingAtWork()
    {
        var book = Running(waiting => { waiting.Status = BookStatus.Waiting; waiting.PartsTotal = 12; waiting.PartsDone = 4; });

        Read(book).ShouldBe(["waiting", "waiting", "waiting", "waiting"]);
    }

    [Fact]
    public void AtTheStart_TheReadingIsAtWork_WithNoCountYet() =>
        Read(Running()).ShouldBe(["now", "waiting", "waiting", "waiting"]);

    [Fact]
    public void WhileTheBookIsRead_TheReadingCountsItsParts() =>
        Read(Running(book => { book.PartsTotal = 12; book.PartsDone = 5; })).ShouldBe(["now 5/12", "waiting", "waiting", "waiting"]);

    [Fact]
    public void OnceEveryPartIsRead_TheCharactersAreMet() =>
        Read(Running(book => { book.PartsTotal = 12; book.PartsDone = 12; })).ShouldBe(["done 12/12", "now", "waiting", "waiting"]);

    [Fact]
    public void TheProfilesAndTheStory_AreAtWorkTogether() =>
        Read(Running(book => { book.PartsTotal = 12; book.PartsDone = 12; book.ProfilesTotal = 10; book.ProfilesDone = 4; }))
            .ShouldBe(["done 12/12", "done", "now 4/10", "now"]);

    [Fact]
    public void TheStoryIsDone_WhenTheBookSaysItIsWritten() =>
        Read(Running(book => { book.PartsTotal = 12; book.PartsDone = 12; book.ProfilesTotal = 10; book.ProfilesDone = 4; book.StoryWritten = true; }))
            .ShouldBe(["done 12/12", "done", "now 4/10", "done"]);

    [Fact]
    public void ThePassages_CountThemselves_OnceTheyAreAtWork()
    {
        var before = Running(book => { book.PartsTotal = 3; book.PartsDone = 3; book.ProfilesTotal = 2; book.ProfilesDone = 2; book.StoryWritten = true; });
        var during = Running(book => { book.PartsTotal = 3; book.PartsDone = 3; book.ProfilesTotal = 2; book.ProfilesDone = 2; book.StoryWritten = true; book.IndexTotal = 340; book.IndexDone = 120; });

        Read(before, withPassages: true)[^1].ShouldBe("waiting");
        Read(during, withPassages: true).ShouldBe(["done 3/3", "done", "done 2/2", "done", "now 120/340"]);
    }

    [Fact]
    public void AnAnalysisThatStopped_SaysWhere_AndKeepsWhatWasDone() =>
        Read(Running(book => { book.Status = BookStatus.Failed; book.PartsTotal = 12; book.PartsDone = 12; book.ProfilesTotal = 10; book.ProfilesDone = 4; }), stopped: true)
            .ShouldBe(["done 12/12", "done", "stopped 4/10", "stopped"]);

    [Fact]
    public void AnAnalysisThatStoppedBeforeReadingAnything_StoppedAtTheReading() =>
        Read(Running(book => book.Status = BookStatus.Failed), stopped: true).ShouldBe(["stopped", "waiting", "waiting", "waiting"]);

    // A restart can leave a book that was still waiting its turn: nothing of it had started.
    [Fact]
    public void ABookInterruptedWhileItWaited_HasNothingStopped() =>
        Read(Running(book => book.Status = BookStatus.Waiting), stopped: true).ShouldBe(["waiting", "waiting", "waiting", "waiting"]);
}
