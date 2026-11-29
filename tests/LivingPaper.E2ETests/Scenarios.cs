using Microsoft.Playwright;
using Shouldly;

namespace LivingPaper.E2ETests;

// The four journeys of PAPER-17, in a real browser, against the real application and a fake language model.

public sealed class AddALanguageModel : E2ETest
{
    [Fact]
    public async Task AProviderThatRefuses_IsNotSaved_ThenTheSameOneThatWorks_IsConnected_AndItsModelsChosen()
    {
        await Page.GotoAsync("/settings");
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Other", Exact = true }).ClickAsync();

        // The provider refuses the key when asked for its models: nothing is saved, and the form says why, with what was typed.
        Llm.RefuseEverything = true;
        await Page.Locator("#add-name").FillAsync("My server");
        await Page.Locator("#add-url").FillAsync(Llm.BaseUrl);
        await Page.Locator("#add-key").FillAsync("wrong-key-not-a-secret");
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Connect and see the models" }).ClickAsync();
        await Assertions.Expect(Page.GetByText("The key was refused (HTTP 401)")).ToBeVisibleAsync();
        await Assertions.Expect(Page.GetByText("Who does what")).ToHaveCountAsync(0);
        await Assertions.Expect(Page.Locator("#add-name")).ToHaveValueAsync("My server");
        await Assertions.Expect(Page.Locator("#add-key")).ToHaveValueAsync(string.Empty);

        // The provider works now: the same form, with the key typed again, leads to its models.
        Llm.RefuseEverything = false;
        await Page.Locator("#add-key").FillAsync("right-key-not-a-secret");
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Connect and see the models" }).ClickAsync();
        await Assertions.Expect(Page.Locator("#model-results .model")).ToHaveCountAsync(2);
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Keep fake-model" }).ClickAsync();
        await Assertions.Expect(Page.GetByText("fake-model was kept. It now does: book analysis, chat.")).ToBeVisibleAsync();
        await Page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "Keep other-model" }).ClickAsync();
        await Assertions.Expect(Page.Locator("#model-done")).ToContainTextAsync("2 models kept");

        // The key is never shown again, in the page or in its source.
        (await Page.ContentAsync()).ShouldNotContain("right-key-not-a-secret");
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Done", Exact = true }).ClickAsync();

        // Another model is chosen for the chat, and the choice is kept after a reload.
        var chat = Page.Locator(".role[data-use=chat]");
        await chat.Locator("summary").ClickAsync();
        await chat.Locator(".option", new LocatorLocatorOptions { HasText = "other-model" }).ClickAsync();
        await Assertions.Expect(Page.GetByText("Chat: other-model was chosen.")).ToBeVisibleAsync();
        await Page.ReloadAsync();
        await Assertions.Expect(chat.Locator(".role__model")).ToContainTextAsync("other-model");
        await Assertions.Expect(Page.Locator(".role[data-use=analysis] .role__model")).ToContainTextAsync("fake-model");
        await Assertions.Expect(Page.GetByText("No model: this is off")).ToHaveCountAsync(0);
        (await Page.ContentAsync()).ShouldNotContain("right-key-not-a-secret");
    }
}

public sealed class AnalyzeABook : E2ETest
{
    [Fact]
    public async Task AnEpubIsAnalyzed_TheLibraryShowsItRunning_ThenTheCharactersAppear()
    {
        await AddTheFakeModelAsync();
        Llm.HoldTheAnalysis();

        await SendTheTestBookAsync();

        // While the model has not answered, the library says the analysis is running, with its progress.
        await Page.GotoAsync("/");
        var row = Page.Locator(".contents__item", new PageLocatorOptions { HasText = TestEpub.Title });
        await Assertions.Expect(row).ToBeVisibleAsync();
        await Assertions.Expect(row.Locator(".status")).ToHaveTextAsync("Analysis in progress");
        await Assertions.Expect(row.Locator("progress")).ToBeVisibleAsync();

        // The model answers: the list changes by itself, with no reload.
        Llm.Release();
        await Assertions.Expect(row.Locator(".status")).ToHaveTextAsync("Analyzed");

        // The page of the book shows the summary and the characters, with the spoiler warning.
        await row.GetByRole(AriaRole.Link, new LocatorGetByRoleOptions { Name = TestEpub.Title }).First.ClickAsync();
        await Assertions.Expect(Page.GetByText("A lonely island at the end of the nineteenth century")).ToBeVisibleAsync();
        await Assertions.Expect(Page.GetByText("Characters know the whole book")).ToBeVisibleAsync();
        await Assertions.Expect(Page.GetByText("Marguerite Voss", new PageGetByTextOptions { Exact = true })).ToBeVisibleAsync();
        await Assertions.Expect(Page.GetByText("Captain Alder", new PageGetByTextOptions { Exact = true })).ToBeVisibleAsync();
    }
}

public sealed class ChatWithACharacter : E2ETest
{
    [Fact]
    public async Task TheReplyArrivesPieceByPiece_ThenTheFullReply_AndTheModelPlaysTheCharacter()
    {
        await AddTheFakeModelAsync();
        await SendTheTestBookAsync();
        await Assertions.Expect(Page.GetByText("Marguerite Voss", new PageGetByTextOptions { Exact = true })).ToBeVisibleAsync();
        await OpenTheChatOfTheFirstCharacterAsync();

        // The model sends the first piece and waits: the page shows a reply that is not finished.
        Llm.HoldTheChatAfterTheFirstPiece();
        await SayAsync("Hello, who are you?");
        var log = Page.Locator("#chat-log");
        await Assertions.Expect(log).ToContainTextAsync("Hello, who are you?");
        await Assertions.Expect(log).ToContainTextAsync(FakeLlm.FirstPiece.Trim());
        await Assertions.Expect(log).Not.ToContainTextAsync("Sit by the fire");

        // The model finishes: the whole reply is there.
        Llm.Release();
        await Assertions.Expect(log).ToContainTextAsync(FakeLlm.Reply);

        // The model was given the profile of the character and the conversation, not only the message.
        var body = Llm.Bodies.Last(b => b.Contains("You play ", StringComparison.Ordinal));
        body.ShouldContain("Marguerite Voss");
        body.ShouldContain("Hello, who are you?");

        // And the story of the book, scene by scene, that the analysis wrote: the character knows what happened.
        body.ShouldContain("Scene 1. A storm rises over the island");
    }

    [Fact]
    public async Task WhenTheModelRefuses_TheErrorIsShownInTheWindow_AndTheMessageGoesBackIntoTheField()
    {
        await AddTheFakeModelAsync();
        await SendTheTestBookAsync();
        await Assertions.Expect(Page.GetByText("Marguerite Voss", new PageGetByTextOptions { Exact = true })).ToBeVisibleAsync();
        await OpenTheChatOfTheFirstCharacterAsync();

        Llm.RefuseTheChat = true;
        await SayAsync("Anyone there?");

        await Assertions.Expect(Page.Locator("#chat-error")).ToBeVisibleAsync();
        await Assertions.Expect(Page.Locator("#chat-error-text")).ToContainTextAsync("The provider refused the request");
        await Assertions.Expect(Page.Locator("#chat-message")).ToHaveValueAsync("Anyone there?");
    }
}

// PAPER-86: with a model for vectorization, a book is indexed by its analysis and the chat gives the passages found.
public sealed class ChatWithThePassagesOfABook : E2ETest
{
    [Fact]
    public async Task ABookIsAddedAndIndexed_ThenItsCharacterAnswersWithPassagesOfTheBook()
    {
        await AddTheFakeModelAsync();
        await Page.GotoAsync("/settings");
        var vectorization = Page.Locator(".role[data-use=embedding]");
        await vectorization.Locator("summary").ClickAsync();
        await vectorization.Locator(".option").ClickAsync();
        await Assertions.Expect(Page.GetByText("Vectorization: fake-model was chosen.")).ToBeVisibleAsync();

        await SendTheTestBookAsync();

        // The page of the book follows the analysis, then says the book is indexed.
        await Assertions.Expect(Page.GetByText("Indexed:")).ToBeVisibleAsync();
        await OpenTheChatOfTheFirstCharacterAsync();
        await SayAsync("What happened during the storm?");
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);

        var body = Llm.Bodies.Last(b => b.Contains("You play ", StringComparison.Ordinal));
        body.ShouldContain("Here are passages of the book");
        body.ShouldNotContain("Here is the story of the book");
        await Assertions.Expect(Page.Locator(".message__note")).ToHaveCountAsync(0);
    }
}

public sealed class TheExamples : E2ETest
{
    [Fact]
    public async Task AnExampleOpensWithoutAnalysis_AndYouCanChatWithItsCharacters()
    {
        await AddTheFakeModelAsync();

        await Page.GotoAsync("/examples");
        await Assertions.Expect(Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Le Malade imaginaire", Exact = true })).ToBeVisibleAsync();
        await Page.GetByRole(AriaRole.Link, new PageGetByRoleOptions { Name = "Le Malade imaginaire" }).First.ClickAsync();

        // It is read only: it is marked as an example, and says so.
        await Assertions.Expect(Page.GetByText("This book is an example, and is read only")).ToBeVisibleAsync();
        await OpenTheChatOfTheFirstCharacterAsync();

        await SayAsync("Bonjour !");
        await Assertions.Expect(Page.Locator("#chat-log")).ToContainTextAsync(FakeLlm.Reply);
        Llm.Bodies.Last(b => b.Contains("You play ", StringComparison.Ordinal)).ShouldContain("Le Malade imaginaire");
    }
}
