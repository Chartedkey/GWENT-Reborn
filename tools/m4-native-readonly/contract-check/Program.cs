using System.Collections;
using System.Reflection;
using System.Runtime.Loader;
using System.Security.Cryptography;
using Mono.Cecil;

const string Profile = "seawolf-profile.gog.com";
const string Deck = "seawolf-deck.gog.com";
const string Inventory = "seawolf-inventory.gog.com";
const string Quests = "gwent-quests.gog.com";
const string Rewards = "seawolf-rewards.gog.com";
const string Rankings = "seawolf-rankings.gog.com";
const string Player = "/users/420001";
const string Dto = "GwentWebServiceClient.DTO.";
const string QuestDto = Dto + "Quest.";
const string Service = "GwentWebServiceClient.Services.";

if (args.Length != 5)
    throw new ArgumentException("Expected Managed and ports for faction wins, matches, wins and empty fixture.");

string managed = Path.GetFullPath(args[0]);
string clientPath = Verify("Assembly-CSharp.dll", "0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f");
string jsonPath = Verify("Newtonsoft.Json.dll", "d74e580231d0c7993745b0355a9b4c747307449f5fa744538ad41fd7120922a4");
using var resolver = new DefaultAssemblyResolver();
resolver.AddSearchDirectory(managed);
AssemblyLoadContext.Default.Resolving += (_, name) =>
{
    string file = Path.Combine(managed, name.Name + ".dll");
    if (!File.Exists(file)) return null;
    using var dependency = ModuleDefinition.ReadModule(file, new ReaderParameters { AssemblyResolver = resolver });
    return LoadTestModule(dependency);
};
using var module = ModuleDefinition.ReadModule(clientPath, new ReaderParameters { AssemblyResolver = resolver });
Assembly client = LoadTestModule(module);
Assembly json = AssemblyLoadContext.Default.LoadFromAssemblyPath(jsonPath);
Type jsonConvert = json.GetType("Newtonsoft.Json.JsonConvert", throwOnError: true)!;
var parse = jsonConvert.GetMethod("DeserializeObject", [typeof(string), typeof(Type)])!;

using var http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false });
http.Timeout = TimeSpan.FromSeconds(5);
int populated = int.Parse(args[1]);
int matches = int.Parse(args[2]);
int wins = int.Parse(args[3]);
int empty = int.Parse(args[4]);

var user = await Read(populated, Profile, Player, Dto + "User");
Require(Value(user, "Id").Equals(420001UL) && Value(Value(user, "Progress"), "Level").Equals(12), "profile ID and level");
var accomplishment = ClientType(Dto + "UserAccomplishment");
var known = Enum.Parse(accomplishment, "ChallengeFundamentals1");
Require(user.GetType().GetMethod("IfHasAccomplishment", [accomplishment])!.Invoke(user, [known]) is true,
    "stock accomplishment marker");
var converter = ClientType("GwentWebServiceClient.StringAccomplishmentConverter");
Require(converter.GetMethod("StringToProgressionStep")!.Invoke(null, ["m4_nilfgaard_wins_50"])!.ToString() == "Unknown",
    "custom accomplishment cannot be presented as a native enum");
var publicProfile = await Read(populated, Profile, Player + "/public", Dto + "PublicProfile");
Require(((IDictionary)Value(Value(publicProfile, "Stats"), "Wins"))["Nilfgaard"] is 17, "faction statistics");

var cards = await Items(populated, Deck, Player + "/cards", Dto + "UserCard");
var decks = await Items(populated, Deck, Player + "/decks?is_current=1&expand=card_definition", Dto + "UserDeck");
Require(cards.Length == 27 && decks.Length == 1, "collection and active deck");
Require(((IEnumerable)Value(decks[0], "UserCards")).Cast<object>().Count() == 26, "deck references");
Require(Value(Value(cards[^1], "CardDefinition"), "Premium") is true, "premium card flag");
var collection = await Read(populated, Deck, Player + "/cards/public", Dto + "PublicProfileCollectionStats");
Require(Value(collection, "FavouriteFaction").ToString() == "Nilfgaard", "public collection faction");
var inventory = await Read(populated, Inventory, Player + "/public", Dto + "PublicProfileInventory");
Require(((IEnumerable)Value(inventory, "EquippedItems")).Cast<object>().Count() == 3, "equipped cosmetics");
Require((await Items(populated, Inventory, Player + "/items", Service + "UserItem")).Length == 4, "inventory");
Require((await Items(populated, Inventory, Player + "/currencies", Service + "UserCurrency")).Length == 3, "currencies");

await Daily(populated, "win_matches", 3, "Nilfgaard");
await Daily(matches, "play_matches", 5, null);
await Daily(wins, "win_matches", 4, null);
var definitions = await Read(populated, Quests, "/quest_definitions", QuestDto + "QuestDefinitions");
Require(((IEnumerable)Value(definitions, "Items")).Cast<object>().Count() == 1, "quest definitions");

var rewards = await Items(populated, Rewards, "/rewards", "GwentWebServiceClient.client.DTO.RewardDefinition");
string[] eventFields = ["EventValueQuestCompleted", "EventValueAccomplishment", "EventValueLevelUp", "EventValueRankUp", "EventValueSeasonEnd"];
Require(rewards.Length == eventFields.Length, "reward event count");
for (int i = 0; i < eventFields.Length; ++i)
    Require(Value(rewards[i], eventFields[i]) != null, "typed " + eventFields[i]);
var descriptions = module.GetType("GwentUnity.MessagesLocalizationHelper").Methods
    .Single(method => method.Name == "GetQuestObjectiveDescription").Body.Instructions
    .Select(instruction => instruction.Operand).OfType<string>().ToHashSet();
Require(new[] { "daily_quest_play_x_maches", "daily_quest_win_x_maches", "daily_quest_win_x_games_as_faction_y" }
    .All(descriptions.Contains), "native Daily localization keys in the original IL");

var allRewards = rewards.Select(row =>
    Value(((IEnumerable)Value(Value(row, "RewardData"), "List")).Cast<object>().Single(), "Rewards")).ToArray();
object[] RewardItems(string kind) => allRewards
    .SelectMany(row => ((IEnumerable)Value(row, kind)).Cast<object>()).ToArray();
Require(RewardItems("Currencies").Select(row => Convert.ToUInt64(Value(row, "id"))).SequenceEqual(new ulong[] { 1, 2, 3 }),
    "Ore, Scraps and Powder");
Require(RewardItems("ItemDefinitions").Select(row => Convert.ToUInt64(Value(row, "id")))
    .SequenceEqual(new ulong[] { 1, 40008, 39999, 29999 }), "keg and three cosmetics");
Require(RewardItems("Cards").Select(row => Convert.ToUInt64(Value(row, "CardDefId"))).SequenceEqual(new ulong[] { 20016201, 11210100 }),
    "premium leader and ordinary card definitions");

var seasons = await Items(populated, Rankings, "/seasons", Dto + "Season");
var current = await Items(populated, Rankings, "/rankings/seasons?is_current=1", Dto + "Season");
Require(seasons.Length == 2 && current.Length == 1 && Value(current[0], "Id").Equals(920UL), "completed and active seasons");
Require(Value(seasons[0], "RankingType").ToString() == "standard", "season kind");
Require(((IEnumerable)Value(seasons[0], "RankBrackets")).Cast<object>().Count() == 2, "season rank thresholds");
Require((DateTime)Value(seasons[0], "EndDate") < DateTime.UtcNow && (DateTime)Value(current[0], "EndDate") > DateTime.UtcNow,
    "season dates");
var rowset = await Items(populated, Rankings, "/seasons/920/leaderboards/all_platforms/users?page=1&limit=7", Dto + "RankedLeaderboardRecord");
Require(rowset.Length == 7 && (string)Value(rowset[1], "Username") == "[M4 BOT] Rivet", "native leaderboard page and marked bot");
Require(Value(rowset[1], "RankPlatform").ToString() == "all_platforms", "leaderboard scope");
var ownRank = await Read(populated, Rankings, "/seasons/920" + Player, Dto + "RankedLeaderboardRecord");
Require((string)Value(ownRank, "Username") == "[M4] Мира", "UTF-8 player name");
var status = await Items(populated, Rankings, Player + "/seasons?season_ids=910,920", Dto + "PlayerSeasonStatus");
Require(status.Length == 2 && Value(status[1], "SeasonId").Equals(920UL), "season membership read model");

Require((await Items(empty, Deck, Player + "/cards", Dto + "UserCard")).Length == 0, "empty collection");
Require((await Items(empty, Deck, Player + "/decks", Dto + "UserDeck")).Length == 0, "empty decks");
Require((await Items(empty, Rankings, "/seasons", Dto + "Season")).Length == 0, "empty seasons");
Require((await Items(empty, Rewards, "/rewards", "GwentWebServiceClient.client.DTO.RewardDefinition")).Length == 0, "empty rewards");
var emptyQuests = await Read(empty, Quests, Player + "/quests?state=active", QuestDto + "UserQuests");
Require(!((IEnumerable)Value(emptyQuests, "Items")).Cast<object>().Any(), "empty active quests");

Console.WriteLine("PASS: original Newtonsoft + client DTOs, native Daily objective and accomplishment conversion, populated and empty fixtures.");

async Task Daily(int port, string goal, int threshold, string? faction)
{
    var userQuests = await Read(port, Quests, Player + "/quests?state=active&type=daily_quest", QuestDto + "UserQuests");
    var quest = ((IEnumerable)Value(userQuests, "Items")).Cast<object>().Single();
    var objective = ClientType("Gwent.Network.Quest.DailyQuestObjective")
        .GetMethod("Create", BindingFlags.Public | BindingFlags.Static)!.Invoke(null, [quest])!;
    Require(Value(objective, "Goal").ToString() == goal, "native Daily goal");
    Require(Value(objective, "GenericCurrentValue").Equals(2) && Value(objective, "GenericCompleteValue").Equals(threshold), "Daily progress");
    object? parsedFaction = objective.GetType().GetField("FactionFilter")!.GetValue(objective);
    Require(parsedFaction?.ToString() == faction, "Daily faction");
}

async Task<object[]> Items(int port, string host, string path, string itemType)
{
    var set = ClientType(Dto + "GOGItemCollection`1").MakeGenericType(ClientType(itemType));
    return ((IEnumerable)Value(await ReadType(port, host, path, set), "Items")).Cast<object>().ToArray();
}

Task<object> Read(int port, string host, string path, string type) => ReadType(port, host, path, ClientType(type));

async Task<object> ReadType(int port, string host, string path, Type type)
{
    using var request = new HttpRequestMessage(HttpMethod.Get, $"http://127.0.0.1:{port}{path}");
    request.Headers.Host = host;
    using var response = await http.SendAsync(request);
    response.EnsureSuccessStatusCode();
    var body = await response.Content.ReadAsStringAsync();
    return parse.Invoke(null, [body, type]) ?? throw new Exception($"Null DTO for {host}{path}");
}

Type ClientType(string type) => client.GetType(type, throwOnError: true)!;

static object Value(object source, string member) =>
    (source.GetType().GetField(member)?.GetValue(source) ?? source.GetType().GetProperty(member)?.GetValue(source))
    ?? throw new Exception($"Missing {source.GetType().Name}.{member}");

static Assembly LoadTestModule(ModuleDefinition input)
{
    // CoreCLR cannot index children below types nested under <Module>.
    // Normalize those roots in memory for the probe, keeping DTO method bodies.
    var globals = input.Types.Single(type => type.Name == "<Module>");
    var moved = globals.NestedTypes.ToArray();
    if (moved.Length == 0) return AssemblyLoadContext.Default.LoadFromAssemblyPath(input.FileName);
    foreach (var type in moved)
    {
        globals.NestedTypes.Remove(type);
        type.DeclaringType = null;
        type.Attributes &= ~Mono.Cecil.TypeAttributes.VisibilityMask;
        input.Types.Add(type);
    }
    using var buffer = new MemoryStream();
    input.Write(buffer);
    buffer.Position = 0;
    var assembly = AssemblyLoadContext.Default.LoadFromStream(buffer);
    Console.WriteLine($"DTO probe: moved {moved.Length} module-nested metadata roots in {assembly.GetName().Name} in memory.");
    return assembly;
}

string Verify(string name, string expected)
{
    string path = Path.Combine(managed, name);
    using var stream = File.OpenRead(path);
    Require(Convert.ToHexStringLower(SHA256.HashData(stream)) == expected, name + " checksum");
    return path;
}

static void Require(bool condition, string check)
{
    if (!condition) throw new Exception("Failed: " + check);
}
