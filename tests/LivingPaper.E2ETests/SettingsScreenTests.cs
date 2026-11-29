using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// PAPER-111 and PAPER-112: the settings and the models of a provider, in a real browser, with and without script.
public sealed class TheModelsOfAProvider : E2ETest
{
    [Fact]
    public async Task TheSearchAnswersAsOneTypes_AndKeepingAModel_DoesNotReloadThePage()
    {
        await ConnectTheFakeProviderAsync();
        var models = Page.Locator("#model-results .model");
        await Assertions.Expect(models).ToHaveCountAsync(2);
        await Page.EvaluateAsync("() => window.stillThere = true");

        await Page.Locator("#model-search").PressSequentiallyAsync("fake");

        await Assertions.Expect(models).ToHaveCountAsync(1);
        await Assertions.Expect(Page.Locator("#model-search")).ToBeFocusedAsync();
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Keep fake-model" }).ClickAsync();
        await Assertions.Expect(Page.GetByText("fake-model was kept.")).ToBeVisibleAsync();
        await Assertions.Expect(Page.Locator("#model-done")).ToContainTextAsync("1 model kept");
        await Assertions.Expect(Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Remove fake-model from your models" })).ToBeFocusedAsync();
        (await Page.EvaluateAsync<bool>("() => window.stillThere === true")).ShouldBeTrue("the page was loaded again");
    }

    [Fact]
    public async Task AListOfTheSettings_IsSearched_WalkedWithTheArrows_AndClosedWithEscape()
    {
        await AddTheFakeModelAsync();
        await Page.GotoAsync("/settings");
        var picker = Page.Locator(".role[data-use=chat] .picker");
        await picker.Locator("summary").ClickAsync();
        var search = picker.Locator("[data-picker-search]");
        await Assertions.Expect(search).ToBeFocusedAsync();

        await search.FillAsync("nothing like it");
        await Assertions.Expect(picker.Locator(".picker__nothing")).ToBeVisibleAsync();
        await search.FillAsync("fake");
        await search.PressAsync("ArrowDown");
        await Assertions.Expect(picker.Locator(".option")).ToBeFocusedAsync();
        await Page.Keyboard.PressAsync("Escape");

        await Assertions.Expect(search).ToBeHiddenAsync();
        await Assertions.Expect(picker.Locator("summary")).ToBeFocusedAsync();
    }
}

// On a phone, with no script: everything is a link or a form, and nothing is wider than the screen.
public sealed class TheSettingsWithoutScript : E2ETest
{
    protected override BrowserNewContextOptions ContextOptions() => new()
    {
        ViewportSize = new ViewportSize { Width = 390, Height = 844 },
        JavaScriptEnabled = false,
    };

    [Theory]
    [InlineData(390)]
    [InlineData(360)]
    public async Task AProviderIsConnected_ItsModelsSearched_OneKept_AndChosen(int width)
    {
        await Page.SetViewportSizeAsync(width, 844);
        await ConnectTheFakeProviderAsync();
        await ShouldFitAsync();

        await Page.Locator("#model-search").FillAsync("fake");
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Search", Exact = true }).ClickAsync();
        await Assertions.Expect(Page.Locator("#model-results .model")).ToHaveCountAsync(1);
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Keep fake-model" }).ClickAsync();
        await Assertions.Expect(Page.GetByText("fake-model was kept.")).ToBeVisibleAsync();
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Done", Exact = true }).ClickAsync();
        await ShouldFitAsync();

        var chat = Page.Locator(".role[data-use=chat]");
        await chat.Locator("summary").ClickAsync();
        await ShouldFitAsync();
        await chat.GetByRole(AriaRole.Button, new LocatorGetByRoleOptions { Name = "Use none" }).ClickAsync();

        await Assertions.Expect(Page.GetByText("Nothing is chosen for chat.")).ToBeVisibleAsync();
        await Assertions.Expect(chat).ToContainTextAsync("No model: this is off");
    }

    private async Task ShouldFitAsync() =>
        (await Page.EvaluateAsync<int>("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")).ShouldBe(0, Page.Url);
}
