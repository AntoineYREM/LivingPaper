using LivingPaper.Domain;
using Shouldly;

namespace LivingPaper.Persistence.Tests;

// PAPER-104: "the story is written" is kept with the progress of a book, and only written in its file while it is true.
public sealed class StoryWrittenTests : IDisposable
{
    private readonly string _directory = Path.Combine(Path.GetTempPath(), "livingpaper-story-written-" + Guid.NewGuid().ToString("N"));

    private static CancellationToken Token => TestContext.Current.CancellationToken;

    public void Dispose() => Directory.Delete(_directory, recursive: true);

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task ItIsReadBackAsItWasSaved(bool written)
    {
        var repository = new JsonBookRepository(_directory);
        var book = new Book(BookId.New(), "Madame Bovary", "bovary.epub", DateTimeOffset.UtcNow) { Status = BookStatus.Running, StoryWritten = written };

        await repository.SaveAsync(book, Token);
        var read = await repository.GetAsync(book.Id, Token);
        var file = await File.ReadAllTextAsync(Path.Combine(_directory, book.Id + ".json"), Token);

        read!.StoryWritten.ShouldBe(written);
        file.Contains("storyWritten", StringComparison.Ordinal).ShouldBe(written);
    }
}
