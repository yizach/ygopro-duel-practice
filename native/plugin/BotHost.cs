using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Collections.Generic;
using System.Threading;
using WindBot;
using WindBot.Game;
using YGOSharp.Network.Enums;

sealed class Identity : IEqualityComparer<object> {
    public new bool Equals(object x, object y) { return ReferenceEquals(x,y); }
    public int GetHashCode(object x) {return RuntimeHelpers.GetHashCode(x);}
}

// Preserve object identity, including executor delegates that close over cards.
// Only managed decision state is captured; the live socket and callbacks stay put.
sealed class BotState {
    static readonly Dictionary<Type, FieldInfo[]> fieldCache = new Dictionary<Type,FieldInfo[]>();
    readonly Dictionary<object,object> images = new Dictionary<object,object>(new Identity());
    static FieldInfo[] Fields(Type t) {
        FieldInfo[] result;
        if(fieldCache.TryGetValue(t,out result))return result;
        var fields=new List<FieldInfo>();
        for(Type p=t;p!=null;p=p.BaseType)
            fields.AddRange(p.GetFields(BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.DeclaredOnly)
                .Where(f=>p!=typeof(GameBehavior) || (f.Name!="_messages" && f.Name!="_packets")));
        return fieldCache[t]=fields.ToArray();
    }
    public void Capture(object obj) {
        if(obj==null || obj is string || obj is Type || obj is MemberInfo || obj is GameClient ||
           obj is YGOSharp.Network.YGOClient || obj is Deck || obj is YGOSharp.OCGWrapper.NamedCard) return;
        Type t=obj.GetType();
        if(t.IsPrimitive || t.IsEnum || t==typeof(decimal) || t==typeof(DateTime) || images.ContainsKey(obj))return;
        if(obj is Delegate) {
            images[obj]=null;
            foreach(var fn in ((Delegate)obj).GetInvocationList())Capture(fn.Target);
        } else if(t.IsArray) {
            Array a=(Array)obj;
            images[obj]=a.Clone();
            if(!t.GetElementType().IsPrimitive)foreach(object v in a)Capture(v);
        } else {
            var fields=Fields(t);
            object[] values=new object[fields.Length];
            images[obj]=values;
            for(int i=0;i<fields.Length;i++){values[i]=fields[i].GetValue(obj);Capture(values[i]);}
        }
    }
    public void Restore() {
        foreach(var item in images) {
            object obj=item.Key;
            if(item.Value==null || obj.GetType().IsValueType)continue;
            if(obj is Array) {Array.Copy((Array)item.Value,(Array)obj,((Array)obj).Length);continue;}
            var fields=Fields(obj.GetType());var values=(object[])item.Value;
            for(int i=0;i<fields.Length;i++)fields[i].SetValue(obj,values[i]);
        }
    }
}
class BotHost {
    static int Main(string[] args) {
        AppDomain.CurrentDomain.AssemblyResolve+=(s,e)=>new AssemblyName(e.Name).Name=="WindBot"?
            Assembly.LoadFrom(Path.GetFullPath("WindBot.exe")):null;
        try {Run(args);return 0;} catch(Exception ex){Console.Error.WriteLine(ex);return 1;}
    }
    [MethodImpl(MethodImplOptions.NoInlining)]
    static void Run(string[] args) {
        WindBot.Config.Load(new string[0]);
        WindBot.Program.InitDatas(args[2]);
        var game=new GameClient(new WindBotInfo { Deck=args[0],Name="WindBot",Host="127.0.0.1",Port=int.Parse(args[1]),Chat=false });
        string temp = null;
        try {
            if (args.Length > 3 && args[0]=="Lucky") {
                temp=Path.GetTempFileName();
                File.WriteAllLines(temp,args[3].Split(',').Select(x=>UInt32.Parse(x).ToString()));
                game.DeckFile=temp;
            }
            game.Start();
        } finally {
            if(temp!=null) File.Delete(temp);
        }
        const BindingFlags flags=BindingFlags.Instance|BindingFlags.NonPublic;
        object behavior=typeof(GameClient).GetField("_behavior",flags).GetValue(game);
        var routes=(IDictionary<StocMessage,Action<BinaryReader>>)typeof(GameBehavior).GetField("_packets",flags).GetValue(behavior);
        var rng=typeof(WindBot.Program).GetField("Rand",BindingFlags.Static|BindingFlags.NonPublic|BindingFlags.Public);
        var states=new Dictionary<int,BotState>();
        routes[(StocMessage)112]=r=>{
            int id=r.ReadInt32();
            var state=new BotState();state.Capture(behavior);state.Capture(rng.GetValue(null));
            states[id]=state;game.Connection.Send((CtosMessage)112,id);
        };
        routes[(StocMessage)113]=r=>{int id=r.ReadInt32();states[id].Restore();game.Connection.Send((CtosMessage)113,id);};
        routes[(StocMessage)114]=r=>{int last=r.ReadInt32();foreach(int id in states.Keys.Where(x=>x>last).ToArray())states.Remove(id);};
        while(game.Connection.IsConnected){game.Tick();Thread.Sleep(1);}
    }
}
