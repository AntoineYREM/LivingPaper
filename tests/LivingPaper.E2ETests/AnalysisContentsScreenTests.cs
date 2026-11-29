using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// PAPER-104: the progress of an analysis as a table of contents, in a real browser on a phone. It moves only while something
// is at work, never for who asks for less motion, and a refresh of the page does not start the movement again.
public sealed class TheContentsOfAnAnalysis : E2ETest
{
    protected override BrowserNewContextOptions ContextOptions() => new() { ViewportSize = new ViewportSize { Width = 390, Height = 844 } };

    private ILocator AtWork => Page.Locator(".toc__item--now");

    [Fact]
    public async Task TheChapterAtWorkMoves_ThroughTheRefreshes_UntilTheCharactersAppear()
    {
        await AddTheFakeModelAsync();
        Llm.HoldTheAnalysis();
        await SendTheTestBookAsync();

        await Assertions.Expect(Page.Locator("h2#progress")).ToHaveTextAsync("Analysis in progress");
        await Assertions.Expect(AtWork).ToHaveCountAsync(1);
        await Assertions.Expect(AtWork).ToContainTextAsync("Reading the book");
        await Assertions.Expect(Page.Locator(".toc__item")).ToHaveCountAsync(4);
        (await MovingAsync()).ShouldBe(1);
        var overflow = await Page.EvaluateAsync<int>("document.documentElement.scrollWidth - document.documentElement.clientWidth");
        overflow.ShouldBeLessThanOrEqualTo(0);

        // The page asks for its progress and updates what changed: the dots that move are the same ones, still moving.
        var dots = await AtWork.Locator(".toc__dots").ElementHandleAsync();
        await Page.WaitForResponseAsync(response => response.Url.Contains("handler=Progress", StringComparison.Ordinal));
        await Page.WaitForResponseAsync(response => response.Url.Contains("handler=Progress", StringComparison.Ordinal));
        (await dots.EvaluateAsync<bool>("node => node.isConnected && node.getAnimations().length === 1")).ShouldBeTrue("the refresh started the motion again");

        Llm.Release();
        await Assertions.Expect(Page.GetByText("Marguerite Voss", new PageGetByTextOptions { Exact = true })).ToBeVisibleAsync();
        await Assertions.Expect(Page.Locator(".toc")).ToHaveCountAsync(0);
    }

    [Fact]
    public async Task NothingMoves_ForWhoAsksForLessMotion()
    {
        await Page.EmulateMediaAsync(new PageEmulateMediaOptions { ReducedMotion = ReducedMotion.Reduce });
        await AddTheFakeModelAsync();
        Llm.HoldTheAnalysis();
        await SendTheTestBookAsync();

        await Assertions.Expect(AtWork).ToHaveCountAsync(1);
        (await MovingAsync()).ShouldBe(0);
        Llm.Release();
    }

    [Fact]
    public async Task NothingMoves_WhenThePageCanNoLongerFollow()
    {
        await AddTheFakeModelAsync();
        Llm.HoldTheAnalysis();
        await SendTheTestBookAsync();
        await Assertions.Expect(AtWork).ToHaveCountAsync(1);

        await Page.RouteAsync("**/*handler=Progress*", route => route.AbortAsync());
        await Assertions.Expect(Page.Locator("#book-progress.is-stale")).ToHaveCountAsync(1);
        (await MovingAsync()).ShouldBe(0);

        await Page.UnrouteAsync("**/*handler=Progress*");
        await Assertions.Expect(Page.Locator("#book-progress.is-stale")).ToHaveCountAsync(0);
        (await MovingAsync()).ShouldBe(1);
        Llm.Release();
    }

    private async Task<int> MovingAsync() => await Page.EvaluateAsync<int>("document.getAnimations().length");
}
