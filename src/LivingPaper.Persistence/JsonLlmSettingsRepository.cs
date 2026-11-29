using System.Text.Json;
using System.Text.RegularExpressions;
using LivingPaper.Application;
using LivingPaper.Domain;

namespace LivingPaper.Persistence;

// The providers and models in {dataDirectory}/settings.json, with the keys encrypted by the ISecretProtector. This file is
// never part of a book export. An existing file that cannot be used is an explicit error, never replaced by empty
// settings: that would silently throw away the user's providers and keys.
// A file of version 1 is converted when it is read; the first save copies it to settings.v1.json before replacing it, so an
// earlier version of the application can be used again. That copy is deleted as soon as it holds a key the user no longer
// has (a provider deleted, a key replaced).
public sealed partial class JsonLlmSettingsRepository(string dataDirectory, ISecretProtector protector) : ILlmSettingsRepository
{
    public const string FileName = "settings.json";

    public const string BackupFileName = "settings.v1.json";

    // A hundred models with long names are some tens of kilobytes: anything this big is not our file.
    public const int MaxFileBytes = 1_048_576;

    private string FilePath => Path.Combine(dataDirectory, FileName);

    private string BackupPath => Path.Combine(dataDirectory, BackupFileName);

    public async Task<LlmSettings> LoadAsync(CancellationToken cancellationToken)
    {
        var path = FilePath;
        if (!File.Exists(path))
        {
            return new LlmSettings();
        }

        if (new FileInfo(path).Length > MaxFileBytes)
        {
            throw new SettingsFileException(FileName, "the file is too large");
        }

        var file = await ReadFileAsync(path, cancellationToken).ConfigureAwait(false);
        try
        {
            return file.SchemaVersion == SettingsFile.FirstSchemaVersion ? FromFirstVersion(file) : FromFile(file);
        }
        catch (ArgumentException exception)
        {
            // Its message says "two providers have the same id/name" or "too many models": no value from the file.
            throw new SettingsFileException(FileName, WithoutParameter(exception.Message));
        }
    }

    public async Task SaveAsync(LlmSettings settings, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(settings);

        var previous = await ReadPreviousAsync(cancellationToken).ConfigureAwait(false);
        if (previous?.SchemaVersion == SettingsFile.FirstSchemaVersion)
        {
            await AtomicFile.WriteAsync(BackupPath, await SharedFile.ReadAllBytesAsync(FilePath, cancellationToken).ConfigureAwait(false), cancellationToken).ConfigureAwait(false);
        }

        // A provider whose key could not be decrypted keeps the text it had in the file: writing it back as "no key" would
        // destroy it on the first unrelated change, and the user could not tell it apart from a provider with no key.
        var kept = StoredKeys(previous);
        var entries = settings.Accounts.Select(account => new ProviderEntry
        {
            Id = account.Id,
            Name = account.Name,
            BaseUrl = account.BaseUrl,
            ProtectedApiKey = settings.UnreadableAccountIds.Contains(account.Id)
                ? kept.GetValueOrDefault(account.Id)
                : account.ApiKey.Length == 0 ? null : protector.Protect(account.ApiKey),
        }).ToList();

        var file = new SettingsFile
        {
            SchemaVersion = SettingsFile.CurrentSchemaVersion,
            Providers = entries,
            Models = [.. settings.Models.Select(ToEntry)],
            AnalysisModelId = settings.AnalysisProviderId,
            ChatModelId = settings.ChatProviderId,
            EmbeddingModelId = settings.EmbeddingProviderId,
        };

        await AtomicFile.WriteAsync(FilePath, JsonSerializer.SerializeToUtf8Bytes(file, SettingsFile.JsonOptions), cancellationToken).ConfigureAwait(false);
        await DropOutdatedBackupAsync(settings, entries, cancellationToken).ConfigureAwait(false);
    }

    private static ModelEntry ToEntry(KeptModel model) => new()
    {
        Id = model.Id,
        ProviderId = model.AccountId,
        Model = model.Model,
        Label = model.Label,
        Kind = model.Kind switch { ModelKind.Chat => "chat", ModelKind.Embedding => "embedding", _ => null },
        Context = model.Context,
        InputPrice = model.InputPrice,
        OutputPrice = model.OutputPrice,
    };

    private LlmSettings FromFile(SettingsFile file)
    {
        var unreadable = new List<string>();
        var accounts = (file.Providers ?? []).Select((entry, index) =>
        {
            var position = $"provider {index + 1}";
            CheckId(entry?.Id, position);
            Check(new LlmProviderDraft(entry!.Name, entry.BaseUrl, string.Empty, null), position, includeModel: false);
            var key = Unprotect(entry, unreadable);
            return new ProviderAccount(entry.Id!, entry.Name!.Trim(), entry.BaseUrl!.Trim(), key);
        }).ToList();
        var models = (file.Models ?? []).Select((entry, index) => ToModel(entry, $"model {index + 1}")).ToList();
        return LlmSettings.Restore(accounts, models, file.AnalysisModelId, file.ChatModelId, file.EmbeddingModelId, unreadable);
    }

    private static KeptModel ToModel(ModelEntry? entry, string position)
    {
        CheckId(entry?.Id, position);
        var model = entry!.Model?.Trim();
        if (string.IsNullOrEmpty(model) || !IsShortText(model))
        {
            throw Broken($"{position}: model is missing or is not valid");
        }

        if (entry.Label is { } label && !IsShortText(label))
        {
            throw Broken($"{position}: label is not valid");
        }

        var kind = entry.Kind switch
        {
            null => ModelKind.Unknown,
            "chat" => ModelKind.Chat,
            "embedding" => ModelKind.Embedding,
            _ => throw Broken($"{position}: kind is not valid"),
        };
        if (entry.Context < 0 || entry.InputPrice < 0 || entry.OutputPrice < 0)
        {
            throw Broken($"{position}: context or price is not valid");
        }

        return new KeptModel(entry.Id!, entry.ProviderId ?? string.Empty, model)
        {
            Label = entry.Label,
            Kind = kind,
            Context = entry.Context,
            InputPrice = entry.InputPrice,
            OutputPrice = entry.OutputPrice,
        };
    }

    // Models that share an address and a key come under one provider. Its id is that of the first of them, so reading the
    // file again gives the same ids; each model keeps its own, so the choices stay.
    private LlmSettings FromFirstVersion(SettingsFile file)
    {
        var entries = file.Providers ?? [];
        var unreadable = new List<string>();
        var models = entries.Select((entry, index) =>
        {
            var position = $"model {index + 1}";
            CheckId(entry?.Id, position);
            Check(new LlmProviderDraft(entry!.Name, entry.BaseUrl, string.Empty, entry.Model), position, includeModel: true);
            var key = Unprotect(entry, unreadable);
            return new LlmProvider(entry.Id!, entry.Name!.Trim(), entry.BaseUrl!.Trim(), key, entry.Model!.Trim());
        }).ToList();

        // The rules of the version: unique ids and names, and no more models than it allowed.
        if (models.Count > LlmProviderLimits.MaxProviders)
        {
            throw Broken($"there are more than {LlmProviderLimits.MaxProviders} language models");
        }

        _ = LlmSettings.Restore(models, null, null);

        var groups = models.GroupBy(model => (
            Address: model.BaseUrl.TrimEnd('/').ToUpperInvariant(),
            Key: unreadable.Contains(model.Id) ? "unreadable " + entries.Single(entry => entry.Id == model.Id).ProtectedApiKey : "key " + model.ApiKey)).ToList();
        var accounts = new List<ProviderAccount>();
        var kept = new List<KeptModel>();
        var unreadableAccounts = new List<string>();
        foreach (var group in groups)
        {
            var first = group.First();
            var preset = ProviderPresets.At(first.BaseUrl);
            var name = Free(preset?.Name ?? first.Name, accounts);
            accounts.Add(new ProviderAccount(first.Id, name, preset?.BaseUrl ?? first.BaseUrl, first.ApiKey));
            if (unreadable.Contains(first.Id))
            {
                unreadableAccounts.Add(first.Id);
            }

            kept.AddRange(group.Select(model => new KeptModel(model.Id, first.Id, model.Model)
            {
                Kind = model.Id == file.EmbeddingProviderId && model.Id != file.AnalysisProviderId && model.Id != file.ChatProviderId
                    ? ModelKind.Embedding
                    : ModelKind.Unknown,
            }));
        }

        // In the order of the file. The same model twice under one provider (two names for it) is kept once, the chosen one
        // first, and the choices follow it.
        var order = models.Select(model => model.Id).ToList();
        var replaced = new Dictionary<string, string>(StringComparer.Ordinal);
        var unique = new List<KeptModel>();
        foreach (var model in kept.OrderBy(model => order.IndexOf(model.Id)))
        {
            if (unique.Find(other => other.AccountId == model.AccountId && other.Model == model.Model) is { } same)
            {
                replaced[model.Id] = same.Id;
            }
            else
            {
                unique.Add(model);
            }
        }

        string? Followed(string? id) => id is not null && replaced.TryGetValue(id, out var other) ? other : id;
        return LlmSettings.Restore(
            accounts, unique, Followed(file.AnalysisProviderId), Followed(file.ChatProviderId), Followed(file.EmbeddingProviderId), unreadableAccounts);
    }

    private static string Free(string name, List<ProviderAccount> accounts)
    {
        var candidate = name;
        for (var number = 2; accounts.Any(account => string.Equals(account.Name, candidate, StringComparison.OrdinalIgnoreCase)); number++)
        {
            var suffix = $" {number}";
            candidate = name[..Math.Min(name.Length, LlmProviderLimits.Name - suffix.Length)] + suffix;
        }

        return candidate;
    }

    // Same rules as when it was added. The errors name the field and the code, never what is in the file.
    private static void Check(LlmProviderDraft draft, string position, bool includeModel)
    {
        var errors = LlmProviderValidator.Validate(draft, [], includeModel);
        if (errors.Count > 0)
        {
            throw Broken($"{position}: {string.Join(", ", errors.Select(error => $"{error.Field} ({error.Code})"))}");
        }
    }

    private static void CheckId(string? id, string position)
    {
        if (!IdPattern().IsMatch(id ?? string.Empty))
        {
            throw Broken($"{position}: the id is missing or is not valid");
        }
    }

    private static bool IsShortText(string text) => text.Length <= LlmProviderLimits.Model && !text.Any(char.IsControl);

    private string Unprotect(ProviderEntry entry, List<string> unreadable)
    {
        var key = string.Empty;
        if (!string.IsNullOrEmpty(entry.ProtectedApiKey) && !protector.TryUnprotect(entry.ProtectedApiKey, out key))
        {
            unreadable.Add(entry.Id!);
            key = string.Empty;
        }

        return key;
    }

    private static SettingsFileException Broken(string problem) => new(FileName, problem);

    private static string WithoutParameter(string message)
    {
        var parameter = message.IndexOf(" (Parameter '", StringComparison.Ordinal);
        return parameter < 0 ? message : message[..parameter];
    }

    private static async Task<SettingsFile> ReadFileAsync(string path, CancellationToken cancellationToken)
    {
        SettingsFile? file;
        try
        {
            var bytes = await SharedFile.ReadAllBytesAsync(path, cancellationToken).ConfigureAwait(false);
            file = JsonSerializer.Deserialize<SettingsFile>(bytes, SettingsFile.JsonOptions);
        }
        catch (JsonException exception)
        {
            // Where it broke ("line 12, position 3"), never what the file contains: it holds encrypted keys.
            throw Broken($"the file is not valid JSON ({exception.GetType().Name}, line {exception.LineNumber}, position {exception.BytePositionInLine})");
        }

        if (file is null)
        {
            throw Broken("the file is empty");
        }

        if (file.SchemaVersion is < SettingsFile.FirstSchemaVersion or > SettingsFile.CurrentSchemaVersion)
        {
            throw Broken($"unsupported schemaVersion {file.SchemaVersion} (expected {SettingsFile.CurrentSchemaVersion})");
        }

        return file;
    }

    // The file as it is now. Null when there is none or it cannot be read.
    private async Task<SettingsFile?> ReadPreviousAsync(CancellationToken cancellationToken)
    {
        try
        {
            return await ReadFileAsync(FilePath, cancellationToken).ConfigureAwait(false);
        }
        catch (Exception exception) when (exception is SettingsFileException or FileNotFoundException or DirectoryNotFoundException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    // The encrypted keys of a file, by provider id. In a file of version 1, the id of a provider is that of its first model.
    private static Dictionary<string, string> StoredKeys(SettingsFile? file) =>
        (file?.Providers ?? [])
            .Where(entry => entry?.Id is not null && !string.IsNullOrEmpty(entry.ProtectedApiKey))
            .GroupBy(entry => entry.Id!, StringComparer.Ordinal)
            .ToDictionary(group => group.Key, group => group.First().ProtectedApiKey!, StringComparer.Ordinal);

    // The copy of the old file must not keep a key the user deleted or replaced.
    private async Task DropOutdatedBackupAsync(LlmSettings settings, List<ProviderEntry> written, CancellationToken cancellationToken)
    {
        if (!File.Exists(BackupPath))
        {
            return;
        }

        SettingsFile copy;
        try
        {
            copy = await ReadFileAsync(BackupPath, cancellationToken).ConfigureAwait(false);
        }
        catch (SettingsFileException)
        {
            return; // Not a file this application wrote or can read: left alone.
        }

        var keys = settings.Accounts.Select(account => account.ApiKey).ToHashSet(StringComparer.Ordinal);
        var texts = written.Select(entry => entry.ProtectedApiKey).ToHashSet(StringComparer.Ordinal);
        var outdated = StoredKeys(copy).Values.Any(stored =>
            protector.TryUnprotect(stored, out var key) ? !keys.Contains(key) : !texts.Contains(stored));
        if (outdated)
        {
            File.Delete(BackupPath);
        }
    }

    // The ids the application makes (32 lower-case hexadecimal characters): they appear in forms and URLs.
    [GeneratedRegex("^[0-9a-f]{32}$", RegexOptions.CultureInvariant)]
    private static partial Regex IdPattern();
}
