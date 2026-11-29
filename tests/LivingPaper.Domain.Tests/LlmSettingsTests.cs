using LivingPaper.Domain;
using Shouldly;

namespace LivingPaper.Domain.Tests;

public class LlmSettingsTests
{
    private static LlmProvider Provider(string id, string name = "Provider", string key = "key") =>
        new(id, name, "https://example.com/v1", key, "model");

    [Fact]
    public void NewSettings_HaveNoProvider_AndNeitherAnalysisNorChatIsEnabled()
    {
        var settings = new LlmSettings();

        settings.Providers.ShouldBeEmpty();
        settings.AnalysisProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBeNull();
        settings.IsAnalysisEnabled.ShouldBeFalse();
        settings.IsChatEnabled.ShouldBeFalse();
    }

    [Fact]
    public void TheFirstProviderAdded_IsSelectedForTheAnalysisAndTheChat()
    {
        var settings = new LlmSettings();
        var first = Provider("a");

        settings.Add(first);

        settings.Providers.ShouldBe([first]);
        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("a");
        settings.AnalysisProvider.ShouldBe(first);
        settings.ChatProvider.ShouldBe(first);
        settings.IsAnalysisEnabled.ShouldBeTrue();
        settings.IsChatEnabled.ShouldBeTrue();
    }

    [Fact]
    public void AnotherProviderAdded_DoesNotChangeTheSelection()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));

        settings.Add(Provider("b", "Second"));

        settings.Providers.Select(provider => provider.Id).ShouldBe(["a", "b"]);
        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("a");
    }

    [Fact]
    public void AddingTheFirstProviderAgain_AfterTheOnlyOneWasRemoved_SelectsItAgain()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.RemoveModel("a");

        settings.Add(Provider("b", "Second"));

        settings.AnalysisProviderId.ShouldBe("b");
        settings.ChatProviderId.ShouldBe("b");
    }

    [Fact]
    public void AddingAProviderWithAnIdAlreadyUsed_Throws()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));

        Should.Throw<InvalidOperationException>(() => settings.Add(Provider("a", "Other name")));
    }

    [Fact]
    public void AddingMoreThanTheMaximumNumberOfProviders_Throws()
    {
        var settings = new LlmSettings();
        for (var index = 0; index < LlmProviderLimits.MaxProviders; index++)
        {
            settings.Add(Provider($"id{index}", $"Name {index}"));
        }

        Should.Throw<InvalidOperationException>(() => settings.Add(Provider("one-too-many", "One too many")));
    }

    // ---- Removing ----

    [Fact]
    public void RemovingTheSelectedProvider_UnselectsIt_AndDisablesAnalysisAndChat()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.Add(Provider("b", "Second"));

        settings.RemoveModel("a").ShouldBeTrue();

        settings.Providers.Select(provider => provider.Id).ShouldBe(["b"]);
        settings.AnalysisProviderId.ShouldBeNull(); // Nothing is chosen in its place.
        settings.ChatProviderId.ShouldBeNull();
        settings.IsAnalysisEnabled.ShouldBeFalse();
        settings.IsChatEnabled.ShouldBeFalse();
    }

    [Fact]
    public void RemovingAProviderSelectedForOnlyOneUse_KeepsTheOtherUse()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.Add(Provider("b", "Second"));
        settings.SelectForChat("b");

        settings.RemoveModel("b");

        settings.ChatProviderId.ShouldBeNull();
        settings.AnalysisProviderId.ShouldBe("a");
        settings.IsAnalysisEnabled.ShouldBeTrue();
        settings.IsChatEnabled.ShouldBeFalse();
    }

    [Fact]
    public void RemovingAProviderThatIsNotSelected_LeavesTheSelectionAlone()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.Add(Provider("b", "Second"));

        settings.RemoveModel("b").ShouldBeTrue();

        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("a");
    }

    [Fact]
    public void RemovingAnUnknownProvider_ReturnsFalse_AndChangesNothing()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));

        settings.RemoveModel("zzz").ShouldBeFalse();

        settings.Providers.Count.ShouldBe(1);
        settings.AnalysisProviderId.ShouldBe("a");
    }

    // ---- Selecting ----

    [Fact]
    public void TheAnalysisAndTheChat_CanUseDifferentProviders()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.Add(Provider("b", "Second"));

        settings.SelectForChat("b");

        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("b");
        settings.ChatProvider!.Id.ShouldBe("b");
    }

    [Fact]
    public void SelectingNothing_DisablesThatUse()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));

        settings.SelectForAnalysis(null);

        settings.AnalysisProviderId.ShouldBeNull();
        settings.IsAnalysisEnabled.ShouldBeFalse();
        settings.IsChatEnabled.ShouldBeTrue();
    }

    [Fact]
    public void SelectingAnUnknownProvider_Throws_AndKeepsThePreviousSelection()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));

        Should.Throw<ArgumentException>(() => settings.SelectForAnalysis("zzz"));
        Should.Throw<ArgumentException>(() => settings.SelectForChat("zzz"));

        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("a");
    }

    // ---- The model for vectorization ----

    [Fact]
    public void TheFirstProvider_IsNotSelectedForVectorization()
    {
        var settings = new LlmSettings();

        settings.Add(Provider("a"));

        settings.EmbeddingProviderId.ShouldBeNull();
        settings.IsEmbeddingEnabled.ShouldBeFalse();
    }

    [Fact]
    public void AFirstProviderThatOnlyVectorizes_IsSelectedForVectorizationAlone()
    {
        var settings = new LlmSettings();

        settings.Add(Provider("a"), onlyVectorizes: true);

        settings.EmbeddingProviderId.ShouldBe("a");
        settings.EmbeddingProvider!.Id.ShouldBe("a");
        settings.IsEmbeddingEnabled.ShouldBeTrue();
        settings.AnalysisProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBeNull();
    }

    [Fact]
    public void ALaterProviderThatOnlyVectorizes_FillsTheEmptyChoiceForVectorization_Alone()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));

        settings.Add(Provider("b", "Second"), onlyVectorizes: true);

        settings.EmbeddingProviderId.ShouldBe("b");
        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("a");
    }

    [Fact]
    public void ALaterProviderThatChats_FillsTheEmptyChoicesForAnalysisAndChat()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"), onlyVectorizes: true);

        settings.Add(Provider("b", "Second"));

        settings.AnalysisProviderId.ShouldBe("b");
        settings.ChatProviderId.ShouldBe("b");
        settings.EmbeddingProviderId.ShouldBe("a");
    }

    [Fact]
    public void AddingAProvider_FillsOnlyTheEmptyChoices_AndNeverReplacesOne()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.Add(Provider("b", "Second"), onlyVectorizes: true);
        settings.SelectForChat(null);

        settings.Add(Provider("c", "Third"));
        settings.Add(Provider("d", "Fourth"), onlyVectorizes: true);

        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("c"); // Emptied by the user, filled by the next model that can.
        settings.EmbeddingProviderId.ShouldBe("b");
    }

    [Fact]
    public void AChoiceIsEmpty_UntilTheThreeUsesHaveAModel()
    {
        var settings = new LlmSettings();
        settings.HasEmptyChoice.ShouldBeTrue();
        settings.Add(Provider("a"));
        settings.HasEmptyChoice.ShouldBeTrue(); // Vectorization.

        settings.Add(Provider("b", "Second"), onlyVectorizes: true);
        settings.HasEmptyChoice.ShouldBeFalse();

        settings.SelectForAnalysis(null);
        settings.HasEmptyChoice.ShouldBeTrue();
    }

    [Fact]
    public void TheModelForVectorization_IsSelectedAndUnselected_WithoutTouchingTheOtherChoices()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.Add(Provider("b", "Second"));

        settings.SelectForEmbedding("b");

        settings.EmbeddingProviderId.ShouldBe("b");
        settings.AnalysisProviderId.ShouldBe("a");
        settings.ChatProviderId.ShouldBe("a");

        settings.SelectForEmbedding(null);

        settings.EmbeddingProviderId.ShouldBeNull();
        settings.IsEmbeddingEnabled.ShouldBeFalse();
    }

    [Fact]
    public void SelectingAnUnknownProviderForVectorization_Throws_AndKeepsThePreviousSelection()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"), onlyVectorizes: true);

        Should.Throw<ArgumentException>(() => settings.SelectForEmbedding("zzz"));

        settings.EmbeddingProviderId.ShouldBe("a");
    }

    [Fact]
    public void RemovingTheModelForVectorization_UnselectsIt()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));
        settings.Add(Provider("b", "Second"));
        settings.SelectForEmbedding("b");

        settings.RemoveModel("b");

        settings.EmbeddingProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBe("a");
    }

    [Fact]
    public void Restore_KeepsTheModelForVectorization_OnlyWhenItExistsAndItsKeyCanBeRead()
    {
        var kept = LlmSettings.Restore([Provider("a")], null, null, embeddingProviderId: "a");
        var gone = LlmSettings.Restore([Provider("a")], null, null, embeddingProviderId: "gone");
        var unreadable = LlmSettings.Restore([Provider("a", key: string.Empty)], null, null, unreadableKeyProviderIds: ["a"], embeddingProviderId: "a");

        kept.EmbeddingProviderId.ShouldBe("a");
        kept.IsEmbeddingEnabled.ShouldBeTrue();
        gone.EmbeddingProviderId.ShouldBeNull();
        unreadable.EmbeddingProviderId.ShouldBe("a");
        unreadable.IsEmbeddingEnabled.ShouldBeFalse();
    }

    // ---- A key that cannot be read ----

    [Fact]
    public void AProviderWhoseKeyCannotBeRead_IsNotUsable_EvenWhenSelected()
    {
        var settings = LlmSettings.Restore([Provider("a", key: string.Empty), Provider("b", "Second")], "a", "b", unreadableKeyProviderIds: ["a"]);

        settings.AnalysisProviderId.ShouldBe("a");
        settings.IsAnalysisEnabled.ShouldBeFalse();
        settings.IsChatEnabled.ShouldBeTrue();
        settings.UnreadableKeyProviderIds.ShouldBe(["a"]);
    }

    // ---- Restoring from a file ----

    [Fact]
    public void Restore_BuildsTheSettingsWithoutSelectingAnythingByItself()
    {
        var settings = LlmSettings.Restore([Provider("a"), Provider("b", "Second")], null, "b");

        settings.Providers.Count.ShouldBe(2);
        settings.AnalysisProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBe("b");
    }

    [Fact]
    public void Restore_IgnoresASelectionOfAProviderThatDoesNotExist()
    {
        var settings = LlmSettings.Restore([Provider("a")], "gone", "gone");

        settings.AnalysisProviderId.ShouldBeNull();
        settings.ChatProviderId.ShouldBeNull();
    }

    [Fact]
    public void Restore_RejectsTwoProvidersWithTheSameIdOrTheSameName()
    {
        Should.Throw<ArgumentException>(() => LlmSettings.Restore([Provider("a"), Provider("a", "Second")], null, null));
        Should.Throw<ArgumentException>(() => LlmSettings.Restore([Provider("a", "Same"), Provider("b", "same")], null, null));
    }

    [Fact]
    public void Restore_RejectsMoreThanTheMaximumNumberOfProviders()
    {
        var providers = Enumerable.Range(0, LlmProviderLimits.MaxProviders + 1).Select(index => Provider($"id{index}", $"Name {index}")).ToList();

        Should.Throw<ArgumentException>(() => LlmSettings.Restore(providers, null, null));
    }

    [Fact]
    public void TheProviderList_CannotBeChangedFromOutside()
    {
        var settings = new LlmSettings();
        settings.Add(Provider("a"));

        settings.Providers.ShouldNotBeAssignableTo<List<LlmProvider>>();
        settings.Providers.ShouldBeAssignableTo<IReadOnlyList<LlmProvider>>();
    }
}
