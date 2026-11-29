using LivingPaper.Application;
using LivingPaper.Domain;

namespace LivingPaper.Evals;

// The settings of the site, with one difference: the model of the chat is the one the tool chose. It lets the real chat of the application
// (CharacterChatService, which reads its model from the settings) play with any model of the list, without changing the site's own choice.
// With a model for vectorization (--embedding), the settings hold the two models of the run and no other: the one for vectorization
// may be a server that the site has not saved.
internal sealed class ChatOverrideSettings(ILlmSettingsRepository site, string chatProviderId, LlmProvider? embedding = null) : ILlmSettingsRepository
{
    public async Task<LlmSettings> LoadAsync(CancellationToken cancellationToken)
    {
        var settings = await site.LoadAsync(cancellationToken).ConfigureAwait(false);
        settings.SelectForChat(chatProviderId);
        if (embedding is null)
        {
            return settings;
        }

        var chat = settings.Models.Single(model => model.Id == chatProviderId);
        var models = new List<KeptModel> { chat };
        var accounts = new List<ProviderAccount> { AccountOf(chat) };
        if (embedding.Id != chat.Id)
        {
            if (settings.Models.FirstOrDefault(model => model.Id == embedding.Id) is { } saved)
            {
                models.Add(saved);
                if (saved.AccountId != chat.AccountId)
                {
                    accounts.Add(AccountOf(saved));
                }
            }
            else
            {
                // A server of this run only. Two providers cannot share a name.
                var name = string.Equals(accounts[0].Name, embedding.Name, StringComparison.OrdinalIgnoreCase)
                    ? embedding.Name + " (vectorization)"
                    : embedding.Name;
                accounts.Add(new ProviderAccount(embedding.Id, name, embedding.BaseUrl, embedding.ApiKey));
                models.Add(new KeptModel(embedding.Id, embedding.Id, embedding.Model));
            }
        }

        return LlmSettings.Restore(accounts, models, null, chat.Id, embedding.Id, settings.UnreadableAccountIds);

        ProviderAccount AccountOf(KeptModel model) => settings.Accounts.Single(account => account.Id == model.AccountId);
    }

    // The tool never writes the settings of the site through this door.
    public Task SaveAsync(LlmSettings settings, CancellationToken cancellationToken) =>
        throw new NotSupportedException("The evaluation tool does not change the settings of the site.");
}
