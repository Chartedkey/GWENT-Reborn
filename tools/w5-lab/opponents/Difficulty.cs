using System;
using System.Reflection;

// Keep the same SearchSettings object: WorkerSearch and the local fallback
// both hold it. Start every tier from the unscaled practice budget.
internal sealed class Difficulty
{
    const BindingFlags Flags = BindingFlags.Public | BindingFlags.NonPublic |
        BindingFlags.Static | BindingFlags.Instance;
    readonly Type practice, tiers, budget;
    readonly FieldInfo settingsField, currentTier, think, time, iterations, extend, sample;
    readonly bool automatic;
    Action restore;

    static FieldInfo Field(Type t, string name)
    {
        return t.GetField(name, Flags) ?? throw new MissingFieldException(t.FullName,name);
    }

    internal Difficulty(Assembly assembly, bool autoClock)
    {
        automatic = autoClock;
        practice = assembly.GetType("GwentAI.Practice.PracticeAI",true);
        tiers = assembly.GetType("GwentAI.Practice.Tiers",true);
        budget = assembly.GetType("GwentAI.Practice.TierBudget",true);
        settingsField = Field(practice,"s_Settings");
        currentTier = Field(practice,"s_Tier");
        think = Field(practice,"s_ThinkMs");
        Type settings = settingsField.FieldType;
        time = Field(settings,"TimeBudgetMs");
        iterations = Field(settings,"Iterations");
        extend = Field(settings,"Extend");
        sample = Field(settings,"RootSample");
    }

    internal static object Budget(Type tiers, Type budget, string name, int ms, int count, bool autoClock)
    {
        var tier = Field(tiers,name).GetValue(null);
        var input = Activator.CreateInstance(budget);
        Field(budget,"ThinkMs").SetValue(input,ms);
        Field(budget,"Iterations").SetValue(input,count);
        Field(budget,"Extend").SetValue(input,1.5d);
        Field(budget,"RootSample").SetValue(input,0d);
        var apply = tiers.GetMethod("Apply",new Type[] { tier.GetType(), budget });
        var result = apply.Invoke(null,new object[] { tier,input });
        if (autoClock)
        {
            // SearchClock.Fast / Balanced / Deliberate, before 1.5x extension.
            int ceiling = name == "Impossible" ? 10000 : name == "Hard" ? 5000 : 3000;
            Field(budget,"ThinkMs").SetValue(result,(int)(ceiling / 1.5));
            Field(budget,"Extend").SetValue(result,1.5d);
        }
        return result;
    }

    internal void Restore()
    {
        if (restore == null) return;
        restore();
        restore = null;
    }

    internal void Enter(string name)
    {
        Restore();
        object settings = settingsField.GetValue(null);
        object tier = Field(tiers,name).GetValue(null);
        object next = Budget(tiers,budget,name,(int)practice.GetMethod("ThinkMs",Flags).Invoke(null,null),
            (int)practice.GetMethod("Iterations",Flags).Invoke(null,null),automatic);
        if (name == "Easy" && Field(settings.GetType(),"Prior").GetValue(settings) == null)
            throw new InvalidOperationException("Easy needs a prior.");
        object oldTier = currentTier.GetValue(null), oldThink = think.GetValue(null);
        object oldTime = time.GetValue(settings), oldCount = iterations.GetValue(settings);
        object oldExtend = extend.GetValue(settings), oldSample = sample.GetValue(settings);
        restore = () =>
        {
            time.SetValue(settings,oldTime);
            iterations.SetValue(settings,oldCount);
            extend.SetValue(settings,oldExtend);
            sample.SetValue(settings,oldSample);
            currentTier.SetValue(null,oldTier);
            think.SetValue(null,oldThink);
        };
        try
        {
            object ms = Field(budget,"ThinkMs").GetValue(next);
            time.SetValue(settings,ms);
            iterations.SetValue(settings,Field(budget,"Iterations").GetValue(next));
            extend.SetValue(settings,Field(budget,"Extend").GetValue(next));
            sample.SetValue(settings,Field(budget,"RootSample").GetValue(next));
            currentTier.SetValue(null,tier);
            think.SetValue(null,ms);
        }
        catch { Restore(); throw; }
    }
}
