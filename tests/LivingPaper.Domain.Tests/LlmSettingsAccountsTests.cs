using LivingPaper.Domain;
using Shouldly;

namespace LivingPaper.Domain.Tests;

// PAPER-109: a provider (an account: name, address, key) holds the models the user kept; the three uses point to a model.
public class LlmSettingsAccountsTests
{
    private static ProviderAccount Account(string id = "p", string name = "OpenRouter", string key = "key") =>
        new(id, name, "https://openrouter.ai/api/v1", key);

    private static KeptModel Model(string id, ModelKind kind = ModelKind.Chat, int? context = 128_000, string account = "p") =>
        new(id, account, "vendor/" + id) { Kind = kind, Context = context };

    private static LlmSettings WithAccount()
    {
        var settings = new LlmSettings();
        settings.AddAccount(Account());
        return settings;
    }

    [Fact]
    public void AKeptModel_IsCalledWithTheAddressAndKeyOfItsProvider()
    {
        var settings = WithAccount();

        settings.Keep(Model("a"));

        settings.Providers.ShouldBe([new LlmProvider("a", "OpenRouter", "https://openrouter.ai/api/v1", "key", "vendor/a")]);
        settings.ChatProvider.ShouldBe(settings.Providers[0]);
    }

    [Fact]
    public void AProviderWithNoKeptModel_IsKept()
    {
        var settings = WithAccount();

        settings.Accounts.ShouldBe([Account()]);
        settings.Models.ShouldBeEmpty();
        settings.Providers.ShouldBeEmpty();
    }

    [Fact]
    public void AModelOfAProviderThatDoesNotExist_IsRefused()
    {
        var settings = WithAccount();

        Should.Throw<InvalidOperationException>(() => settings.Keep(Model("a", account: "gone")));
    }

    [Fact]
    public void TheSameModelOfTheSameProvider_CannotBeKeptTwice()
    {
        var settings = WithAccount();
        settings.Keep(Model("a"));

        Should.Throw<InvalidOperationException>(() => settings.Keep(new KeptModel("b", "p", "vendor/a")));
    }

    [Fact]
    public void TwoProviders_CannotHaveTheSameName()
    {
        var settings = WithAccount();

        Should.Throw<InvalidOperationException>(() => settings.AddAccount(Account("q", "openrouter")));
    }

    // ---- A kept model fills the uses that have none ----

    [Theory]
    [InlineData(128_000, true, true)]
    [InlineData(64_000, true, true)]
    [InlineData(63_999, false, true)]
    [InlineData(8_192, false, true)]
    [InlineData(8_191, false, false)]
    [InlineData(null, true, true)] // The provider did not say: nothing is refused.
    public void AChatModel_FillsTheEmptyUsesItsContextAllows(int? context, bool analysis, bool chat)
    {
        var settings = WithAccount();

        settings.Keep(Model("a", context: context));

        settings.AnalysisProviderId.ShouldBe(analysis ? "a" : null);
        settings.ChatProviderId.ShouldBe(chat ? "a" : null);
        settings.EmbeddingProviderId.ShouldBeNull();
    }

    [Fact]
    public void AnEmbeddingModel_FillsVectorizationAlone()
    {
        var settings = WithAccount();

        settings.Keep(Model("v", ModelKind.Embedding, 8_192));

        settings.EmbeddingProviderId.ShouldBe("v");
        settings.AnalysisProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBeNull();
    }

    [Fact]
    public void AModelKeptWithoutFilling_ChangesNoChoice()
    {
        var settings = WithAccount();

        settings.Keep(Model("v", ModelKind.Embedding), fill: false);

        settings.EmbeddingProviderId.ShouldBeNull();
        settings.Models.Count.ShouldBe(1);
    }

    [Fact]
    public void AChoiceAlreadyMade_IsNeverReplaced()
    {
        var settings = WithAccount();
        settings.Keep(Model("a"));

        settings.Keep(Model("b"));

        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("a");
    }

    // ---- What a model can do ----

    [Theory]
    [InlineData(ModelKind.Chat, 100_000, true, true, false)]
    [InlineData(ModelKind.Chat, 10_000, false, true, false)]
    [InlineData(ModelKind.Chat, 4_000, false, false, false)]
    [InlineData(ModelKind.Embedding, 8_192, false, false, true)]
    [InlineData(ModelKind.Embedding, 2_000, false, false, true)]
    [InlineData(ModelKind.Embedding, 512, false, false, false)]
    [InlineData(ModelKind.Unknown, null, true, true, true)]
    public void AModel_FitsAUse_ByItsKindAndItsContext(ModelKind kind, int? context, bool analysis, bool chat, bool embedding)
    {
        var model = Model("a", kind, context);

        ModelRequirements.Fits(model, ModelUse.Analysis).ShouldBe(analysis);
        ModelRequirements.Fits(model, ModelUse.Chat).ShouldBe(chat);
        ModelRequirements.Fits(model, ModelUse.Embedding).ShouldBe(embedding);
        ModelRequirements.IsUsable(model).ShouldBe(analysis || chat || embedding);
    }

    // ---- Removing, deleting, replacing the key ----

    [Fact]
    public void RemovingAModel_KeepsItsProvider_AndEmptiesTheUsesThatChoseIt()
    {
        var settings = WithAccount();
        settings.Keep(Model("a"));

        settings.RemoveModel("a").ShouldBeTrue();

        settings.Accounts.Count.ShouldBe(1);
        settings.Models.ShouldBeEmpty();
        settings.AnalysisProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBeNull();
        settings.RemoveModel("a").ShouldBeFalse();
    }

    [Fact]
    public void DeletingAProvider_DeletesItsModels_AndEmptiesTheirUses_AndLeavesTheOthers()
    {
        var settings = WithAccount();
        settings.AddAccount(Account("q", "Ollama"));
        settings.Keep(Model("a"));
        settings.Keep(Model("v", ModelKind.Embedding, account: "q"));

        settings.RemoveAccount("p").ShouldBeTrue();

        settings.Accounts.Select(account => account.Id).ShouldBe(["q"]);
        settings.Models.Select(model => model.Id).ShouldBe(["v"]);
        settings.ChatProviderId.ShouldBeNull();
        settings.EmbeddingProviderId.ShouldBe("v");
        settings.RemoveAccount("p").ShouldBeFalse();
    }

    [Fact]
    public void AReplacedKey_IsUsedByTheKeptModels_AndMakesAnUnreadableProviderUsableAgain()
    {
        var settings = LlmSettings.Restore([Account(key: string.Empty)], [Model("a")], "a", "a", null, unreadableAccountIds: ["p"]);
        settings.IsChatEnabled.ShouldBeFalse();

        settings.ReplaceKey("p", "new-key").ShouldBeTrue();

        settings.IsChatEnabled.ShouldBeTrue();
        settings.ChatProvider!.ApiKey.ShouldBe("new-key");
        settings.UnreadableAccountIds.ShouldBeEmpty();
        settings.ReplaceKey("gone", "key").ShouldBeFalse();
    }

    [Fact]
    public void Restore_DropsAChoiceOfAModelThatDoesNotExist_AndRefusesAModelWithNoProvider()
    {
        var settings = LlmSettings.Restore([Account()], [Model("a")], "gone", "a", "gone");

        settings.AnalysisProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBe("a");
        settings.EmbeddingProviderId.ShouldBeNull();
        Should.Throw<ArgumentException>(() => LlmSettings.Restore([Account()], [Model("a", account: "gone")], null, null, null));
    }

    [Fact]
    public void AProviderNeverPrintsItsKeyOrItsAddress()
    {
        var text = new ProviderAccount("p", "OpenRouter", "https://user:secret@host/v1", "sk-secret").ToString();

        text.ShouldNotContain("sk-secret");
        text.ShouldNotContain("secret@host");
    }
}
