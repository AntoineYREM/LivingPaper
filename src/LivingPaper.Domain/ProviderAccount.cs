using System.Text;

namespace LivingPaper.Domain;

// A provider the user connected: any OpenAI-compatible API, with its address and key once for all the models kept from it.
// The key is a secret and the address may carry credentials, so the record's automatic ToString prints neither.
public sealed record ProviderAccount(string Id, string Name, string BaseUrl, string ApiKey)
{
    private bool PrintMembers(StringBuilder builder)
    {
        builder.Append("Id = ").Append(Id).Append(", Name = ").Append(Name);
        return true;
    }
}
