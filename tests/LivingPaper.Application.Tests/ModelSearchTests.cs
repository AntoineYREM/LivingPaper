using LivingPaper.Application;
using LivingPaper.Domain;
using Shouldly;

namespace LivingPaper.Application.Tests;

// PAPER-112: searching the list of a provider.
public class ModelSearchTests
{
    private static readonly CatalogModel Big = new("deepseek/deepseek-v4.1-flash") { Label = "DeepSeek: Flash", Kind = ModelKind.Chat, Context = 1_000_000, InputPrice = 0.05m, OutputPrice = 0.5m };
    private static readonly CatalogModel Free = new("vendor/free-chat") { Kind = ModelKind.Chat, Context = 32_000, InputPrice = 0m, OutputPrice = 0m };
    private static readonly CatalogModel Tiny = new("vendor/tiny") { Kind = ModelKind.Chat, Context = 4_000 };
    private static readonly CatalogModel Vectors = new("baai/bge-m3") { Kind = ModelKind.Embedding, Context = 8_194, InputPrice = 0.01m };
    private static readonly CatalogModel ShortVectors = new("baai/bge-base") { Kind = ModelKind.Embedding, Context = 512 };
    private static readonly CatalogModel Unknown = new("gpt-5");

    private static readonly CatalogModel[] All = [Big, Free, Tiny, Vectors, ShortVectors, Unknown];

    private static ModelSearchResult Find(string? query = null, ModelFilter filter = ModelFilter.All, bool freeOnly = false, params string[] kept) =>
        ModelSearch.Find(All, kept, query, filter, freeOnly);

    [Fact]
    public void WithNothingAsked_TheModelsTooSmallForAnyUse_AreHidden_AndCounted()
    {
        var found = Find();

        found.Models.ShouldBe([Big, Free, Vectors, Unknown]);
        found.Hidden.ShouldBe(2);
    }

    [Theory]
    [InlineData("flash deepseek", "deepseek/deepseek-v4.1-flash")] // Every word, in any order.
    [InlineData("  DEEPSEEK:  ", "deepseek/deepseek-v4.1-flash")] // In the name shown.
    [InlineData("v4.1", "deepseek/deepseek-v4.1-flash")] // In the id.
    [InlineData("bge", "baai/bge-m3")]
    public void TheWords_AreLookedForInTheNameAndTheId(string query, string expected) =>
        Find(query).Models.ShouldHaveSingleItem().Id.ShouldBe(expected);

    [Fact]
    public void AHiddenModelThatMatches_IsCounted_SoItsAbsenceIsExplained()
    {
        var found = Find("tiny");

        found.Models.ShouldBeEmpty();
        found.Hidden.ShouldBe(1);
    }

    // A list of names only says nothing of the kind: the model is offered under both.
    [Fact]
    public void TheFilters_KeepTheModelsOfAKind_AndThoseOfUnknownKind()
    {
        var chat = Find(filter: ModelFilter.Chat);
        var embedding = Find(filter: ModelFilter.Embedding);

        chat.Models.ShouldBe([Big, Free, Unknown]);
        chat.Hidden.ShouldBe(1);
        embedding.Models.ShouldBe([Vectors, Unknown]);
        embedding.Hidden.ShouldBe(1);
    }

    [Fact]
    public void FreeOnly_KeepsTheModelsSaidToCostNothing() => Find(freeOnly: true).Models.ShouldBe([Free]);

    [Fact]
    public void TheKeptModelsComeFirst_AndAKeptOneIsNeverHidden()
    {
        var found = Find(kept: ["vendor/tiny", "gpt-5"]);

        found.Models.ShouldBe([Tiny, Unknown, Big, Free, Vectors]);
        found.Hidden.ShouldBe(1);
    }
}
