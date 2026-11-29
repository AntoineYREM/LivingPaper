using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// PAPER-101: how a conversation ends. A reply that stops halfway stays on the page and is said to be interrupted, and
// leaving a conversation, by the way back or by closing the page, asks first.
public sealed class TheEndOfAConversation : E2ETest
{
    private const string Cut = "Interrupted: the rest of this reply did not arrive.";

    private ILocator Field => Page.Locator("#chat-message");

    private ILocator Question => Page.Locator("#chat-leave");

    private ILocator Back => Page.Locator(".chat-head__back");

    [Theory]
    [InlineData(390, 844)]
    [InlineData(360, 640)]
    public async Task AReplyThatIsCut_StaysAndSaysSo_WithTheErrorInTheConversation_AndSendOnTheScreen(int width, int height)
    {
        await OpenTheChatAsync();
        await Page.SetViewportSizeAsync(width, height);

        await SayAndCutAsync("Why do you never tell her yourself?");

        var reply = Page.Locator(".message--character");
        await Assertions.Expect(reply).ToHaveCountAsync(1);
        await Assertions.Expect(reply).ToContainTextAsync(FakeLlm.FirstPiece.Trim());
        await Assertions.Expect(reply).ToContainTextAsync(Cut);
        await Assertions.Expect(reply).ToHaveClassAsync(new System.Text.RegularExpressions.Regex("message--cut"));
        await Assertions.Expect(Page.Locator(".message--user")).ToHaveCountAsync(1);
        await Assertions.Expect(Page.Locator("#chat-window #chat-error")).ToBeInViewportAsync();
        await Assertions.Expect(Field).ToHaveValueAsync("Why do you never tell her yourself?");
        var overflow = await Page.EvaluateAsync<int>("document.documentElement.scrollHeight - document.documentElement.clientHeight");
        overflow.ShouldBeLessThanOrEqualTo(0, "the page scrolls while an error is shown");
        var send = await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Send" }).BoundingBoxAsync();
        send.ShouldNotBeNull();
        (send.Y + send.Height).ShouldBeLessThanOrEqualTo(height, "the Send button is under the screen");
    }

    [Fact]
    public async Task TheNextMessage_DoesNotCarryTheInterruptedReply()
    {
        await OpenTheChatAsync();
        await SayAndCutAsync("First try");

        await SayAsync("Second try");
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);

        var sent = Llm.Bodies[^1];
        sent.ShouldContain("Second try");
        sent.ShouldNotContain("First try");
        sent.ShouldNotContain(FakeLlm.FirstPiece.Trim());
        await Assertions.Expect(Page.Locator("#chat-error")).ToBeHiddenAsync();
        await Assertions.Expect(Page.Locator(".message--cut")).ToHaveCountAsync(1); // What was received stays on the page.
    }

    [Fact]
    public async Task AnErrorInAnEmptyConversation_IsSeenUnderTheIntroduction_OnASmallScreen()
    {
        await OpenTheChatAsync();
        await Page.SetViewportSizeAsync(360, 640);
        Llm.RefuseTheChat = true;

        await SayAsync("Anyone there?");

        await Assertions.Expect(Page.Locator("#chat-error")).ToBeInViewportAsync();
        await Assertions.Expect(Page.Locator(".message")).ToHaveCountAsync(0);
    }

    [Fact]
    public async Task WithNoMessage_TheWayBackLeavesAtOnce()
    {
        await OpenTheChatAsync();

        await Back.ClickAsync();

        await Assertions.Expect(Page.Locator("#profile")).ToBeVisibleAsync();
    }

    [Fact]
    public async Task OnceSomethingWasSaid_TheWayBackAsks_StayKeepsTheConversation_AndLeaveGoes()
    {
        await OpenTheChatAsync();
        await SayAsync("Bonjour !");
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
        await Assertions.Expect(Question).ToBeHiddenAsync();
        var browserDialogs = 0;
        Page.Dialog += async (_, dialog) =>
        {
            browserDialogs++;
            await dialog.DismissAsync();
        };

        // With the keyboard: the question opens on "Stay", Escape closes it and gives the focus back to the way back.
        await Back.FocusAsync();
        await Page.Keyboard.PressAsync("Enter");
        await Assertions.Expect(Page.GetByRole(AriaRole.Alertdialog, new PageGetByRoleOptions { Name = "Leave this conversation?" })).ToBeVisibleAsync();
        await Assertions.Expect(Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Stay" })).ToBeFocusedAsync();
        await Page.Keyboard.PressAsync("Escape");
        await Assertions.Expect(Question).ToBeHiddenAsync();
        await Assertions.Expect(Back).ToBeFocusedAsync();

        await Back.ClickAsync();
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Stay" }).ClickAsync();
        await Assertions.Expect(Question).ToBeHiddenAsync();
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);

        await Back.ClickAsync();
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Leave and lose it" }).ClickAsync();
        await Assertions.Expect(Page.Locator("#profile")).ToBeVisibleAsync();
        browserDialogs.ShouldBe(0); // The reader already said yes: the browser does not ask again.
    }

    [Fact]
    public async Task ClosingOrReloadingTheConversation_MakesTheBrowserAsk()
    {
        await OpenTheChatAsync();
        await SayAsync("Bonjour !");
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
        var asked = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        Page.Dialog += async (_, dialog) =>
        {
            asked.TrySetResult(dialog.Type);
            await dialog.DismissAsync();
        };

        await Page.EvaluateAsync("setTimeout(() => location.reload(), 0)");

        (await asked.Task.WaitAsync(TimeSpan.FromSeconds(10), TestContext.Current.CancellationToken)).ShouldBe("beforeunload");
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
    }

    private async Task OpenTheChatAsync()
    {
        await AddTheFakeModelAsync();
        await Page.GotoAsync("/examples");
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Le Malade imaginaire" }).First.ClickAsync();
        await OpenTheChatOfTheFirstCharacterAsync();
    }

    // The model writes the first piece of its reply, then the connection drops.
    private async Task SayAndCutAsync(string message)
    {
        Llm.HoldTheChatAfterTheFirstPiece();
        await SayAsync(message);
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.FirstPiece.Trim());
        Llm.CutTheChat = true;
        Llm.Release();
        await Assertions.Expect(Page.Locator("#chat-error")).ToBeVisibleAsync();
        Llm.CutTheChat = false;
    }
}
