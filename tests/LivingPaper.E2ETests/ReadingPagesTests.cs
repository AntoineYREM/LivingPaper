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

    // PAPER-100: from an empty library to a first conversation.
    [Fact]
    public async Task FromAnEmptyLibrary_TheFirstChatButton_IsOnTheFirstScreenOfTheBook_AndOfTheSheet()
    {
        await AddTheFakeModelAsync();
        await Page.GotoAsync("/");
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Try an example" }).TapAsync();
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = Book }).First.ClickAsync();
        await Assertions.Expect(Page.Locator("h1")).ToHaveTextAsync(Book);

        await ShouldBeOnTheFirstScreenAsync(Page.Locator("a[href$='/chat']").First);
        await Page.Locator(".cast__link").First.TapAsync();
        await Assertions.Expect(Page.Locator("#profile")).ToBeVisibleAsync();
        await ShouldBeOnTheFirstScreenAsync(Page.Locator("a[href$='/chat']").First);
    }

    // The name and the actions share a line on a computer; on a phone the actions come under the description.
    [Theory]
    [InlineData(390, false)]
    [InlineData(1280, true)]
    public async Task TheCast_PutsTheActionsBesideTheName_OnlyWhenThereIsRoom(int width, bool beside)
    {
        await AddTheFakeModelAsync();
        await Page.SetViewportSizeAsync(width, 844);
        await OpenTheExampleAsync();

        var entry = Page.Locator(".cast__entry").First;
        var name = await entry.Locator(".cast__name").BoundingBoxAsync();
        var note = await entry.Locator(".cast__note").BoundingBoxAsync();
        var actions = await entry.Locator(".cast__actions").BoundingBoxAsync();
        var row = await entry.BoundingBoxAsync();

        name.ShouldNotBeNull();
        note.ShouldNotBeNull();
        actions.ShouldNotBeNull();
        row.ShouldNotBeNull();
        (actions.Y < note.Y).ShouldBe(beside);
        (name.Y < note.Y).ShouldBeTrue("the name comes before the description");
        (actions.Y + actions.Height <= row.Y + row.Height).ShouldBeTrue();
    }

    private static async Task ShouldBeOnTheFirstScreenAsync(ILocator button)
    {
        await Assertions.Expect(button).ToBeVisibleAsync();
        var box = await button.BoundingBoxAsync();
        box.ShouldNotBeNull();
        (box.Y + box.Height).ShouldBeLessThanOrEqualTo(844, "the first chat button is under the first screen");
    }

    private async Task OpenTheExampleAsync()
    {
        await Page.GotoAsync("/examples");
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = Book }).First.ClickAsync();
        await Assertions.Expect(Page.Locator("h1")).ToHaveTextAsync(Book);
    }
}
