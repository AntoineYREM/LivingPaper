using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// The pages that lead to a conversation, on a phone of 390 x 844: the library, a book, the sheet of a character.
public sealed class TheWayToAConversation : E2ETest
{
    private const string Book = "Le Malade imaginaire";

    protected override BrowserNewContextOptions ContextOptions() => new()
    {
        ViewportSize = new ViewportSize { Width = 390, Height = 844 },
        DeviceScaleFactor = 2,
        IsMobile = true,
        HasTouch = true,
    };

    // PAPER-48: the way back is easy to touch, and sits right above the title it goes back from.
    [Fact]
    public async Task TheWayBack_IsEasyToTouch_AndCloseToTheTitle()
    {
        await OpenTheExampleAsync();

        var back = await Page.Locator(".crumb a").BoundingBoxAsync();
        var title = await Page.Locator("h1").BoundingBoxAsync();

        back.ShouldNotBeNull();
        title.ShouldNotBeNull();
        back.Height.ShouldBeGreaterThanOrEqualTo(43.5f);
        (title.Y - (back.Y + back.Height)).ShouldBeInRange(0, 16);
    }

    private async Task OpenTheExampleAsync()
    {
        await Page.GotoAsync("/examples");
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = Book }).First.ClickAsync();
        await Assertions.Expect(Page.Locator("h1")).ToHaveTextAsync(Book);
    }
}
