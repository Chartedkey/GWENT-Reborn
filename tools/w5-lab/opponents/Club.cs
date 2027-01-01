// Shared by the Mono plugin and the Windows editor. No game references.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace Reborn.Casual
{
    internal sealed class Bot
    {
        internal readonly string Id, Faction;
        internal string Tier;
        internal bool Enabled=true;
        internal string[] Allowed;
        internal string Name;
        internal int Style;
        internal Bot(string id, string name, string faction, string tier, int style)
        { Id = id; Name = name; Faction = faction; Tier = tier; Style = style; }
    }

    internal sealed class Build
    {
        internal readonly string Key, Title, Faction;
        internal readonly int Leader;
        internal readonly int[] Cards;
        internal readonly bool Strong, Odd;
        internal Build(string key, string title, string faction, int leader, int[] cards, bool strong, bool odd)
        {
            Key = key; Title = title; Faction = faction; Leader = leader;
            Cards = cards; Array.Sort(Cards); Strong = strong; Odd = odd;
        }
        internal bool Fits(Bot bot)
        {
            if(!bot.Enabled || (bot.Allowed!=null && !bot.Allowed.Contains(Key)))return false;
            return bot.Id == "strategist" ? Strong : bot.Id == "experimenter" ? Odd : Faction == bot.Faction;
        }
        internal bool Close(Build other)
        {
            if (Leader != other.Leader || Faction != other.Faction) return false;
            int a = 0, b = 0, common = 0;
            while (a < Cards.Length && b < other.Cards.Length)
            {
                if (Cards[a] < other.Cards[b]) a++;
                else if (Cards[a] > other.Cards[b]) b++;
                else { common++; a++; b++; }
            }
            return Math.Max(Cards.Length, other.Cards.Length) - common <= 2;
        }
        internal static string Signature(string faction, int leader, IEnumerable<int> cards)
        {
            return faction + "/" + leader + "/" + string.Join(",", cards.OrderBy(x => x).Select(x => x.ToString()).ToArray());
        }
    }

    internal sealed class Club
    {
        internal Bot[] Bots = Catalog.Bots();
        internal string Pick = "auto";
        internal readonly string Home;
        internal string Settings { get { return Path.Combine(Home, "settings.tsv"); } }
        internal static bool ValidName(string name)
        {
            return Regex.IsMatch(name, @"\A[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 _-]{0,15}\z") && name.Trim() == name;
        }
        internal Club(string home)
        {
            Home = home;
            ReadLocal();
            ReadShared();
        }

        void ReadLocal()
        {
            if (Directory.Exists(Home) && (File.GetAttributes(Home) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException();
            if (!File.Exists(Settings)) return;
            if ((File.GetAttributes(Settings) & FileAttributes.ReparsePoint) != 0) throw new InvalidDataException();
            if (new FileInfo(Settings).Length > 4096) throw new InvalidDataException();
            var lines = File.ReadAllLines(Settings, Encoding.UTF8);
            bool legacy = lines.Length == 8;
            var saved = legacy ? Bots.Take(7).ToArray() : Bots;
            if (lines.Length != saved.Length + 1 || !(lines[0] == "auto" || saved.Any(x => x.Id == lines[0])))
                throw new InvalidDataException();
            Pick = lines[0];
            foreach (var b in saved)
            {
                string[] p = lines.Single(x => x.StartsWith(b.Id + "\t", StringComparison.Ordinal)).Split('\t');
                if (p.Length != 3 || !ValidName(p[2]) || !Regex.IsMatch(p[1], "^[0-7]$")) throw new InvalidDataException();
                b.Style = int.Parse(p[1]); b.Name = p[2];
            }
            // The first seven ids belong to the original pilot. Keep edited names
            // even when one happens to match a newly introduced default.
            if (legacy)
            {
                var used = new HashSet<string>(saved.Select(x => x.Name),StringComparer.OrdinalIgnoreCase);
                foreach (var b in Bots.Skip(7))
                {
                    string original = b.Name;
                    for (int n=2; !used.Add(b.Name); n++) b.Name = original + "-" + n;
                }
            }
            if (Bots.Select(x => x.Name).Distinct(StringComparer.OrdinalIgnoreCase).Count() != Bots.Length)
                throw new InvalidDataException();
        }
        internal bool Shared { get { return Revision != null; } }
        internal string Revision;
        Bot[] localBots;

        static string Digest(byte[] bytes)
        {
            using(var sha=System.Security.Cryptography.SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-","").ToLowerInvariant();
        }

        static byte[] ReadBounded(string path,int bound)
        {
            var info=new FileInfo(path);
            if(!info.Exists || info.Length<1 || info.Length>bound ||
               (info.Attributes & FileAttributes.ReparsePoint)!=0) throw new InvalidDataException();
            return File.ReadAllBytes(path);
        }

        void ReadShared()
        {
            try
            {
                var parent=new DirectoryInfo(Home);
                foreach(var label in new[]{"Opponents",null,"ByProfile","History","Profiles"})
                {
                    if(parent==null || (label!=null && parent.Name!=label)) return;
                    parent=parent.Parent;
                }
                if(parent==null)return;
                var settings=Path.Combine(parent.FullName,"Settings");
                var lan=Path.Combine(settings,"LAN");
                var path=Path.Combine(lan,"Casual.v1");
                if(!File.Exists(path) || ((File.GetAttributes(settings)|File.GetAttributes(lan)) & FileAttributes.ReparsePoint)!=0)return;
                string file=new UTF8Encoding(false,true).GetString(ReadBounded(path,65536));
                int cut=file.IndexOf('\n');
                if(cut!=132)return;
                string body=file.Substring(cut+1);
                string expected="C1\t"+Digest(ReadBounded(Path.Combine(lan,"Device.v1"),16384))+"\t"+Digest(Encoding.UTF8.GetBytes(body));
                if(file.Substring(0,cut)!=expected)return;
                var lines=body.Split('\n');
                long revision;
                if(lines.Length!=Bots.Length+2 || lines[lines.Length-1]!="" ||
                   !long.TryParse(lines[0],out revision) || revision<0)return;
                var shared=Catalog.Bots();
                for(int i=0;i<shared.Length;i++)
                {
                    var p=lines[i+1].Split('\t');
                    var b=shared[i];
                    if(p.Length!=6||p[0]!=b.Id||!Regex.IsMatch(p[1],@"\A[0-7]\z")||!ValidName(p[2])||
                       !new[]{"Easy","Normal","Hard","Impossible"}.Contains(p[3])||(p[4]!="0"&&p[4]!="1"))return;
                    string[] keys=p[5].Split(',');
                    if(keys.Length>Catalog.All.Length||keys.Distinct().Count()!=keys.Length||
                       keys.Any(k=>!Catalog.All.Any(d=>d.Key==k&&d.Fits(b))))return;
                    b.Style=int.Parse(p[1]); b.Name=p[2]; b.Tier=p[3]; b.Enabled=p[4]=="1"; b.Allowed=keys;
                }
                if(!shared.Any(b=>b.Enabled)||shared.Select(b=>b.Name).Distinct(StringComparer.OrdinalIgnoreCase).Count()!=shared.Length)return;
                localBots=Bots;
                Bots=shared;
                Revision=lines[0];
            }
            catch(Exception) { /* Cache absent or unusable. Keep the local roster. */ }
        }

        internal string Serialize()
        {
            return Pick + "\n" + string.Join("\n", (localBots??Bots).Select(b => b.Id + "\t" + b.Style + "\t" + b.Name).ToArray()) + "\n";
        }

        // Snapshot columns: record key (UTC), identity, result from the player's side,
        // AI build key, title, tier, displayed name and cosmetic preset.
        internal IEnumerable<string[]> History()
        {
            if (!Directory.Exists(Home)) yield break;
            foreach (var path in Directory.GetFiles(Home, "*.match").OrderByDescending(x => x, StringComparer.Ordinal))
            {
                string[] row;
                try
                {
                    if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0 || new FileInfo(path).Length > 1024) continue;
                    row = File.ReadAllText(path, Encoding.UTF8).Split('\t');
                }
                catch (IOException) { continue; }
                if (row.Length == 8 && row[0] == Path.GetFileNameWithoutExtension(path)
                    && Regex.IsMatch(row[0], @"\A[0-9]{8}-[0-9]{6}--?[0-9]{1,10}\z")
                    && Bots.Any(x => x.Id == row[1]) && (row[2] == "W" || row[2] == "D" || row[2] == "L"))
                    yield return row;
            }
        }

        internal bool Finish(string key, Bot bot, Build deck, string result, string tier)
        {
            if (!Regex.IsMatch(key, @"\A[0-9]{8}-[0-9]{6}--?[0-9]{1,10}\z") ||
                !(result == "W" || result == "D" || result == "L")) return false;
            Directory.CreateDirectory(Home);
            string path = Path.Combine(Home, key + ".match");
            if (File.Exists(path)) return false;
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.WriteAllText(temp, string.Join("\t", new[] { key, bot.Id, result, deck.Key,
                    deck.Title, tier, bot.Name, bot.Style.ToString() }), new UTF8Encoding(false));
                File.Move(temp, path);
                return true;
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }

        internal static Build Select(Build[] available, Build[] recent, Random random)
        {
            if (available.Length == 0) return null;
            var pool = available;
            foreach (var past in recent)
            {
                var fresh = pool.Where(x => !past.Close(x)).ToArray();
                if (fresh.Length == 0) fresh = pool.Where(x => x.Key != past.Key).ToArray();
                if (fresh.Length > 0) pool = fresh;
            }
            var groups = pool.GroupBy(x => x.Faction).OrderBy(g => g.Key, StringComparer.Ordinal).ToArray();
            var faction = groups[random.Next(groups.Length)].OrderBy(x => x.Key, StringComparer.Ordinal).ToArray();
            return faction[random.Next(faction.Length)];
        }

        internal Build Choose(Build[] available, Random random, out Bot bot)
        {
            var history = History();
            var latest = history.FirstOrDefault();
            var choices = Bots.Where(b => available.Any(x => x.Fits(b))).ToArray();
            bot = null;
            if (choices.Length == 0) return null;
            var candidate = choices.FirstOrDefault(b => b.Id == Pick);
            if (candidate == null)
            {
                if (Pick != "auto" && !Shared) return null;
                if (latest != null && choices.Length > 1)
                    choices = choices.Where(b => b.Id != latest[1]).ToArray();
                candidate = choices[random.Next(choices.Length)];
            }
            bot = candidate;
            var last = history.Where(h => h[1] == candidate.Id).Take(2).Concat(latest == null ? new string[0][] : new[] { latest })
                .SelectMany(h => Catalog.All.Where(d => d.Key == h[3])).ToArray();
            return Select(available.Where(x => x.Fits(candidate)).ToArray(), last, random);
        }
    }
}
