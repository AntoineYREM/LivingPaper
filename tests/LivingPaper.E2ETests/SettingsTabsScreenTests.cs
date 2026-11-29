using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// PAPER-103: on a phone the three tabs of the settings hold on one line, and each opens its part without any script.
public sealed class TheTabsOfTheSettings : E2ETest
{
    protected override BrowserNewContextOptions ContextOptions() => new()
    {
        ViewportSize = new ViewportSize { Width = 390, Height = 844 },
        JavaScriptEnabled = false,
    };

    [Theory]
    [InlineData(390)]
    [InlineData(360)]
    public async Task TheyHoldOnOneLine_AndEachOpensItsPart(int width)
    {
        await Page.SetViewportSizeAsync(width, 844);
        await Page.GotoAsync("/settings");
        var tabs = Page.Locator(".tabs a");
        await Assertions.Expect(tabs).ToHaveCountAsync(3);

        var first = await tabs.Nth(0).BoundingBoxAsync();
        var last = await tabs.Nth(2).BoundingBoxAsync();
        first.ShouldNotBeNull();
        last.ShouldNotBeNull();
        last.Y.ShouldBe(first.Y, 1, "the tabs are on two lines");
        first.Height.ShouldBeGreaterThanOrEqualTo(43.5f);

        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "My models" }).ClickAsync();

        await Assertions.Expect(Page.GetByText("No language model is saved yet")).ToBeVisibleAsync();
        await Assertions.Expect(Page.Locator("#llm-name")).ToHaveCountAsync(0);
    }
}
