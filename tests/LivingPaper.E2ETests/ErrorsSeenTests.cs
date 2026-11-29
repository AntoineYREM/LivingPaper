using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// PAPER-37: on a small screen, with no script, a refused form is seen at once: its summary is on the screen and has the focus.
public sealed class ARefusedFormWithoutScript : E2ETest
{
    protected override BrowserNewContextOptions ContextOptions() => new()
    {
        ViewportSize = new ViewportSize { Width = 390, Height = 844 },
        JavaScriptEnabled = false,
    };

    [Fact]
    public async Task TheSummaryIsOnTheScreen_HasTheFocus_AndLeadsToTheFieldToCorrect()
    {
        Llm.RefuseEverything = true;
        await Page.GotoAsync("/settings");
        await Page.Locator("#llm-name").FillAsync("My model");
        await Page.Locator("#llm-base-url").FillAsync(Llm.BaseUrl);
        await Page.Locator("#llm-api-key").FillAsync("wrong-key-not-a-secret");
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Get the models" }).ClickAsync();

        var summary = Page.Locator("#error-summary");
        await Assertions.Expect(summary).ToBeFocusedAsync();
        await Assertions.Expect(summary).ToBeInViewportAsync();
        await Assertions.Expect(summary).ToContainTextAsync("The model was not added");

        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Go to the field to correct" }).ClickAsync();

        await Assertions.Expect(Page.Locator("#llm-api-key")).ToBeInViewportAsync();
        Page.Url.ShouldEndWith("#llm-api-key");
    }
}
