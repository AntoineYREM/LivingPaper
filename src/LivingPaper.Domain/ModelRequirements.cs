namespace LivingPaper.Domain;

// The three things a language model is chosen for.
public enum ModelUse
{
    Analysis,
    Chat,
    Embedding,
}

// What a model needs to serve a use. A model whose kind or context the provider did not give is never refused: the
// application does not know, and the call itself will tell.
public static class ModelRequirements
{
    // The notes of a long novel are read at once when the characters and the story are written (see AnalysisOptions).
    public const int AnalysisContext = 64_000;

    // The system prompt with the passages and the conversation (docs/specs/rag.md).
    public const int ChatContext = 8_192;

    // A passage of at most 2,000 characters with its scene.
    public const int EmbeddingContext = 2_000;

    public static int MinimumContext(ModelUse use) => use switch
    {
        ModelUse.Analysis => AnalysisContext,
        ModelUse.Chat => ChatContext,
        _ => EmbeddingContext,
    };

    public static bool Fits(ModelKind kind, int? context, ModelUse use)
    {
        var wrongKind = use == ModelUse.Embedding ? kind == ModelKind.Chat : kind == ModelKind.Embedding;
        return !wrongKind && (context is null || context >= MinimumContext(use));
    }

    public static bool Fits(KeptModel model, ModelUse use)
    {
        ArgumentNullException.ThrowIfNull(model);
        return Fits(model.Kind, model.Context, use);
    }

    // False for a model that can serve no use: it is not offered.
    public static bool IsUsable(ModelKind kind, int? context) =>
        Fits(kind, context, ModelUse.Chat) || Fits(kind, context, ModelUse.Embedding);

    public static bool IsUsable(KeptModel model)
    {
        ArgumentNullException.ThrowIfNull(model);
        return IsUsable(model.Kind, model.Context);
    }
}
