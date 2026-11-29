using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// PAPER-43: the chat on a small screen, from its empty conversation to a conversation under way. The page never scrolls: the
// conversation does, inside its window, and the Send button stays on the screen.
public sealed class TheChatOnASmallScreen : E2ETest
{
    private const string Starter = "What do you want most?";

    protected override BrowserNewContextOptions ContextOptions() => new()
    {
        ViewportSize = new ViewportSize { Width = 390, Height = 844 },
        DeviceScaleFactor = 2,
        IsMobile = true,
        HasTouch = true,
    };

    private ILocator Field => Page.Locator("#chat-message");

    private ILocator Intro => Page.Locator("#chat-intro");

    [Theory]
    [InlineData(390, 844)]
    [InlineData(360, 640)]
    public async Task ThePageDoesNotScroll_AndSendStaysOnTheScreen(int width, int height)
    {
        await OpenTheChatAsync();
        await Page.SetViewportSizeAsync(width, height);

        await Assertions.Expect(Page.Locator(".masthead")).ToBeHiddenAsync();
        await ShouldHoldInTheScreenAsync(height, "an empty conversation");

        await Field.FillAsync("One line\nTwo lines\nThree lines\nFour lines\nFive lines\nSix lines\nSeven lines");
        await ShouldHoldInTheScreenAsync(height, "a long message being written");

        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Send" }).TapAsync();
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
        await SayAsync("And then?");
        await Assertions.Expect(Page.Locator(".message--character")).ToHaveCountAsync(2);
        await ShouldHoldInTheScreenAsync(height, "a conversation");
    }

    [Fact]
    public async Task AnOpening_IsSentAtOnce_AndTheIntroductionLeaves()
    {
        await OpenTheChatAsync();
        var asked = Llm.ChatRequests;

        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = Starter }).TapAsync();

        await Assertions.Expect(Page.Locator(".message--user")).ToHaveTextAsync(new System.Text.RegularExpressions.Regex(System.Text.RegularExpressions.Regex.Escape(Starter)));
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
        await Assertions.Expect(Intro).ToBeHiddenAsync();
        await Assertions.Expect(Field).ToHaveValueAsync(string.Empty);
        Llm.ChatRequests.ShouldBe(asked + 1);
        Llm.Bodies[^1].ShouldContain(Starter);
    }

    [Fact]
    public async Task AnOpening_LeavesWhatWasBeingWrittenInTheField()
    {
        await OpenTheChatAsync();
        await Field.FillAsync("My own words");

        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = Starter }).TapAsync();

        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
        await Assertions.Expect(Field).ToHaveValueAsync("My own words");
    }

    [Fact]
    public async Task WhenTheFirstMessageFails_TheIntroductionComesBack()
    {
        await OpenTheChatAsync();
        Llm.RefuseTheChat = true;

        await SayAsync("Anyone there?");

        await Assertions.Expect(Page.Locator("#chat-error")).ToBeVisibleAsync();
        await Assertions.Expect(Intro).ToBeVisibleAsync();
        await Assertions.Expect(Field).ToHaveValueAsync("Anyone there?");
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)] // A browser that cannot size a field to its text by itself: the script does it.
    public async Task TheField_IsOneLine_GrowsWithTheText_ThenStops_AndShrinksOnceSent(bool withoutFieldSizing)
    {
        if (withoutFieldSizing)
        {
            await Page.AddInitScriptAsync("const supports = CSS.supports.bind(CSS); CSS.supports = (...args) => args[0] === 'field-sizing' ? false : supports(...args);");
        }

        await OpenTheChatAsync();
        if (withoutFieldSizing)
        {
            await Page.AddStyleTagAsync(new PageAddStyleTagOptions { Content = ".chat__composer .textarea { field-sizing: fixed !important; }" });
        }

        var oneLine = await HeightOfTheFieldAsync();
        oneLine.ShouldBeInRange(40, 52);

        await Field.FillAsync("One\nTwo\nThree");
        var threeLines = await HeightOfTheFieldAsync();
        threeLines.ShouldBeGreaterThan(oneLine + 30);

        await Field.FillAsync(string.Join('\n', Enumerable.Repeat("Another line", 30)));
        (await HeightOfTheFieldAsync()).ShouldBeLessThanOrEqualTo(145); // 9rem, then the text scrolls inside the field.

        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Send" }).TapAsync();
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
        (await HeightOfTheFieldAsync()).ShouldBe(oneLine, 1);
    }

    private async Task OpenTheChatAsync()
    {
        await AddTheFakeModelAsync();
        await Page.GotoAsync("/examples");
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Le Malade imaginaire" }).First.ClickAsync();
        await OpenTheChatOfTheFirstCharacterAsync();
    }

    private async Task<double> HeightOfTheFieldAsync() => await Field.EvaluateAsync<double>("field => field.getBoundingClientRect().height");

    private async Task ShouldHoldInTheScreenAsync(int height, string what)
    {
        var overflow = await Page.EvaluateAsync<int>("document.documentElement.scrollHeight - document.documentElement.clientHeight");
        overflow.ShouldBeLessThanOrEqualTo(0, $"the page scrolls by {overflow} px with {what}");
        var box = await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Send" }).BoundingBoxAsync();
        box.ShouldNotBeNull();
        (box.Y >= 0 && box.Y + box.Height <= height).ShouldBeTrue($"the Send button is outside the screen with {what}");
    }
}
