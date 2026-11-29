using LivingPaper.Application;
using LivingPaper.Infrastructure;
using LivingPaper.Persistence;
using LivingPaper.Web;
using LivingPaper.Web.Localization;
using Microsoft.AspNetCore.DataProtection;

// In development only, `dotnet run` takes its variables from .env (found in this or a parent folder), as Docker Compose does.
if (Environment.GetEnvironmentVariable("ASPNETCORE_ENVIRONMENT") == "Development"
    && DotEnvFile.Find(Directory.GetCurrentDirectory()) is { } dotEnv)
{
    DotEnvFile.Load(dotEnv);
}

// Composition root: the only place where the layers are wired together.
var builder = WebApplication.CreateBuilder(args);

// The filter tells an expired form from any other refused request, for the error page (PAPER-37).
builder.Services.AddRazorPages().AddMvcOptions(options => options.Filters.Add<ExpiredFormFilter>());
// The addresses written by the pages are in lowercase (/settings, /books/{id}), see CanonicalAddressMiddleware (PAPER-59).
builder.Services.AddRouting(options => options.LowercaseUrls = true);

// The texts of the interface (Resources/*.json, embedded). An invalid file stops the application here. English only for now: the
// LANGUAGES setting ("en,fr") brings French back (PAPER-57).
builder.Services.AddTextLocalization(builder.Configuration["LANGUAGES"]);

// Everything the application stores (prompts, books, settings) lives in this one directory: a Docker volume in
// production. Set DATA_DIRECTORY to move it; by default it is ./data next to where the application runs.
var dataDirectory = Path.GetFullPath(builder.Configuration["DATA_DIRECTORY"] ?? "data");
builder.Services.AddSingleton<IPromptProvider>(new FilePromptProvider(dataDirectory));

// One factory for the whole application: its clients share a connection pool. It builds a client for each language
// model of the settings (PAPER-5) when the analysis or the chat needs one.
builder.Services.AddSingleton<IChatModelFactory, OpenAiCompatibleChatModelFactory>();
// The same for the embedding models, which turn texts into vectors.
builder.Services.AddSingleton<IEmbeddingModelFactory, OpenAiCompatibleEmbeddingModelFactory>();

// The traces of the calls to the language models (PAPER-75): sent to Langfuse only when LANGFUSE_PUBLIC_KEY and
// LANGFUSE_SECRET_KEY are set. Without them nothing is exported. The prompts and replies, which hold the text of the books and of the
// conversations, are recorded only with LANGFUSE_CAPTURE_CONTENT=true.
var langfuse = LangfuseSettings.Read(builder.Configuration);
builder.Services.AddSingleton(new LlmTracingOptions { CaptureContent = langfuse?.CaptureContent ?? false });
if (langfuse is not null)
{
    builder.Services.AddLangfuseTracing(langfuse);
}

// The API keys of the language models are encrypted before they are written to data/settings.json. The encryption keys
// are kept in data/keys, so a restart can read them again; deleting that folder makes the saved keys unreadable (the
// settings then say so and the models must be added again). In a container (Linux) they are not themselves encrypted:
// see the README for what that protects against.
builder.Services.AddDataProtection()
    .SetApplicationName("LivingPaper")
    .PersistKeysToFileSystem(new DirectoryInfo(Path.Combine(dataDirectory, "keys")));
builder.Services.AddSingleton<ISecretProtector, DataProtectionSecretProtector>();
builder.Services.AddSingleton<ILlmSettingsRepository>(services =>
    new JsonLlmSettingsRepository(dataDirectory, services.GetRequiredService<ISecretProtector>()));
builder.Services.AddSingleton<ILlmConnectionTester, LlmConnectionTester>();
// The list of models a provider offers (PAPER-26), and the drafts kept in memory between "get the models" and "save".
builder.Services.AddSingleton<IModelCatalog, OpenAiCompatibleModelCatalog>();
builder.Services.AddSingleton<PendingProviderStore>();
builder.Services.AddSingleton<LlmSettingsService>();

// The passages of the books and their vectors (PAPER-83): data/rag.db, created at the first save only.
builder.Services.AddSingleton<IPassageIndex>(new SqlitePassageIndex(Path.Combine(dataDirectory, "rag.db")));

// The books (PAPER-7): one JSON file each in data/books, and the text of a book kept in data/uploads only until its
// analysis has finished. The reader of EPUB and PDF files is an adapter; the service is what the pages call.
builder.Services.AddSingleton<IBookRepository>(new JsonBookRepository(Path.Combine(dataDirectory, "books")));
builder.Services.AddSingleton<IBookTextStore>(new FileBookTextStore(Path.Combine(dataDirectory, "uploads")));
builder.Services.AddSingleton<IBookTextExtractor, BookTextExtractor>();

// The file of an exported book (PAPER-12): the format of a book of the library, also the one of the examples.
builder.Services.AddSingleton<IBookArchive, JsonBookArchive>();

// The examples (PAPER-11): public-domain books already analyzed, the *.json files of examples/ in the repository, copied next to
// the application (and into the Docker image). EXAMPLES_DIRECTORY moves them. Read only.
var examplesDirectory = Path.GetFullPath(builder.Configuration["EXAMPLES_DIRECTORY"] ?? Path.Combine(AppContext.BaseDirectory, "examples"));
builder.Services.AddSingleton<IExampleCatalog>(new JsonExampleCatalog(examplesDirectory));
builder.Services.AddSingleton(TimeProvider.System);
builder.Services.AddSingleton<BookService>();
// The search of passages in the chat (PAPER-86): RAG_QUERY_MODE and RAG_PASSAGES tune it.
builder.Services.AddSingleton(RagSettings.Read(builder.Configuration, langfuse?.CaptureContent ?? false));
builder.Services.AddSingleton<PassageRetriever>();
builder.Services.AddSingleton<CharacterChatService>();
builder.Services.AddScoped<BookPresenter>();

// The analysis of the books (PAPER-8): a background service runs it one book at a time, with the language model chosen in
// the settings. The pages talk to it through IAnalysisScheduler. ANALYSIS_PAGES_PER_PART and ANALYSIS_PARALLEL_CALLS tune it.
builder.Services.AddSingleton(AnalysisSettings.Read(builder.Configuration));
builder.Services.AddSingleton<IAnalysisStepStore>(new JsonAnalysisStepStore(Path.Combine(dataDirectory, "books")));
builder.Services.AddSingleton<BookIndexer>();
builder.Services.AddSingleton<BookAnalyzer>();
builder.Services.AddSingleton<BookAnalysisWorker>();
builder.Services.AddSingleton<IAnalysisScheduler>(services => services.GetRequiredService<BookAnalysisWorker>());
builder.Services.AddHostedService(services => services.GetRequiredService<BookAnalysisWorker>());

var app = builder.Build();

if (langfuse is not null)
{
    // Scheme, host and port only: Authority holds no user name or password.
    var address = $"{langfuse.Endpoint.Scheme}://{langfuse.Endpoint.Authority}";
    if (langfuse.CaptureContent)
    {
        app.Logger.LangfuseTracingOnWithContent(address);
    }
    else
    {
        app.Logger.LangfuseTracingOnMetadataOnly(address);
    }
}

try
{
    await PromptFileSynchronizer.EnsureAsync(dataDirectory, app.Lifetime.ApplicationStopping);
}
catch (PromptFileException exception)
{
    // The application starts anyway so the user can still reach the pages; the same error is raised, with the same
    // message, each time a prompt is used. The file is never overwritten. The message holds no prompt text.
    app.Logger.PromptsFileUnusable(exception.Message);
}

// The examples are read at start, like the prompts: one that is not valid is ignored with a warning, the others stay.
var examples = await app.Services.GetRequiredService<IExampleCatalog>().ListAsync(app.Lifetime.ApplicationStopping);
foreach (var ignored in examples.Unreadable)
{
    app.Logger.ExampleIgnored(ignored.StorageName, ignored.Reason);
}

app.Logger.ExamplesLoaded(examples.Books.Count);

// 0.3.0: books that still have a random identifier get the address of their title (before any page or analysis can use them).
foreach (var (from, to) in await BookAddressMigration.RunAsync(
    Path.Combine(dataDirectory, "books"), Path.Combine(dataDirectory, "uploads"), examples.Books.Select(book => book.Id.ToString()), app.Lifetime.ApplicationStopping))
{
    app.Logger.BookAddressChanged(from, to);
}

// An error nobody foresaw (a full disk, a bug) gets a page that shows nothing of the exception (PAPER-37). In
// development the page of the framework, with its details, stays.
if (!app.Environment.IsDevelopment())
{
    app.UseExceptionHandler("/error");
}

// Serves wwwroot: the style sheets, the fonts and the images of the application, all its own (nothing from a CDN).
app.UseStaticFiles();
// One address per page: capitals and the old singular addresses are redirected for good (before the status pages and the routing).
app.UseMiddleware<CanonicalAddressMiddleware>();
// An error status with no body is answered by the error page, in the language of the visitor, with the status kept.
app.UseStatusCodePagesWithReExecute("/error/{0}");
app.UseTextLocalization();
app.MapRazorPages();
app.MapExport();

app.Run();

// Makes the entry point visible to WebApplicationFactory<Program> in the integration tests.
public partial class Program;
