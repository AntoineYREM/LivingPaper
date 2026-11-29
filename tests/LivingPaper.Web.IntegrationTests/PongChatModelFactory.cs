using System.Runtime.CompilerServices;
using LivingPaper.Application;
using LivingPaper.Domain;
using Microsoft.Extensions.DependencyInjection;
using Shouldly;

namespace LivingPaper.Web.IntegrationTests;

// A provider that never leaves the process and answers "pong": enough to save a model and to have one to chat with.
internal sealed class PongChatModelFactory : IChatModelFactory
{
    // The page of a book or of a character only offers the chat when a model is chosen for it.
    public static async Task ChooseAChatModelAsync(LivingPaperFactory factory) =>
        (await factory.Services.GetRequiredService<LlmSettingsService>().AddAsync(
            new LlmProviderDraft("OpenAI", "https://api.openai.com/v1", "sk-pong-key", "gpt-5-nano"), TestContext.Current.CancellationToken)).Succeeded.ShouldBeTrue();

    public IChatModel Create(LlmProvider provider, bool retryPassingFailures = true) => new Model();

    private sealed class Model : IChatModel
    {
        public async IAsyncEnumerable<string> StreamReplyAsync(IReadOnlyList<ChatMessage> messages, ChatUsageMeter? usage, [EnumeratorCancellation] CancellationToken cancellationToken)
        {
            await Task.Yield();
            yield return "pong";
        }

        public Task<string> CompleteAsync(IReadOnlyList<ChatMessage> messages, ChatUsageMeter? usage, CancellationToken cancellationToken) => Task.FromResult("pong");
    }
}
