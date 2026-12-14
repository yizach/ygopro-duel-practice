using System;
using System.Linq;
using System.IO;
using Mono.Cecil;
using Mono.Cecil.Cil;

// The practice controller owns the decision timeline. Process its two boundary
// messages in the Unity queue so that a new response never races the old board.
static class PracticeView {
    const int Begin = 238, End = 239, Park = 240, Resume = 241;

    static MethodDefinition Method(TypeDefinition type, string name) {
        return type.Methods.Single(m => m.Name == name);
    }
    static FieldDefinition Field(TypeDefinition type, string name) {
        return type.Fields.Single(f => f.Name == name);
    }
    static FieldDefinition Flag(TypeDefinition type, string name) {
        var flag = new FieldDefinition(name, FieldAttributes.Assembly | FieldAttributes.Static,
                                       type.Module.TypeSystem.Boolean);
        type.Fields.Add(flag);
        return flag;
    }
    static void SkipDuringRestore(MethodDefinition method, FieldDefinition restoring) {
        var body = method.Body;
        var il = body.GetILProcessor();
        var first = body.Instructions.First();
        var completed = new VariableDefinition(method.ReturnType);
        body.Variables.Add(completed);
        body.InitLocals = true;
        il.InsertBefore(first, il.Create(OpCodes.Ldsfld, restoring));
        il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
        il.InsertBefore(first, il.Create(OpCodes.Ldloc, completed));
        il.InsertBefore(first, il.Create(OpCodes.Ret));
    }
    // Unity initially assigns a generic card texture while the face is loading.
    // Keep the icon and selection controls live, but only reveal the real face.
    static void BindPopupFace(ModuleDefinition mod) {
        var item = mod.GetType("MDPro3.UI.PopupDuelSelectCardItem");
        var state = item.NestedTypes.Single(t => t.Name.StartsWith("<RefreshCard>"));
        var move = Method(state, "MoveNext");
        var writes = move.Body.Instructions.Where(i => i.Operand is MethodReference &&
            ((MethodReference)i.Operand).Name == "set_texture").ToArray();
        if (writes.Length != 2) throw new InvalidOperationException("Unexpected card image loader");
        var enable = mod.GetMemberReferences().OfType<MethodReference>().First(m =>
            m.DeclaringType.FullName == "UnityEngine.Behaviour" && m.Name == "set_enabled");
        var il = move.Body.GetILProcessor();
        foreach (var write in writes) {
            var next = write.Next;
            il.InsertBefore(next, il.Create(OpCodes.Ldloc_1));
            il.InsertBefore(next, il.Create(OpCodes.Ldfld, Field(item,"cardFace")));
            il.InsertBefore(next, il.Create(write == writes[0] ? OpCodes.Ldc_I4_0 : OpCodes.Ldc_I4_1));
            il.InsertBefore(next, il.Create(OpCodes.Callvirt, enable));
        }
    }
    // A texture belongs to the shared cache. A disappearing popup or card can
    // cancel its own wait, but must not cancel another card's in-flight read.
    // For Unity bundles, cancellation after LoadFromFileAsync has begun can
    // strand the bundle before the code that calls Unload(false).
    static void CompleteRead(TypeDefinition owner, string operation, string call) {
        var state = owner.NestedTypes.Single(t => t.Name.StartsWith("<" + operation + ">"));
        var body = Method(state, "MoveNext").Body;
        var invoke = body.Instructions.Single(i => i.Operand is MethodReference &&
                     ((MethodReference)i.Operand).Name == call);
        var token = invoke.Previous;
        if (token.OpCode != OpCodes.Ldfld || token.Operand != Field(state,"token") ||
            token.Previous.OpCode != OpCodes.Ldarg_0)
            throw new InvalidOperationException("Unexpected loader: " + operation);
        token.Previous.OpCode = OpCodes.Nop;
        token.OpCode = OpCodes.Call;
        token.Operand = owner.Module.ImportReference(typeof(System.Threading.CancellationToken)
                                .GetProperty("None").GetGetMethod());
    }

    // Old close-up tweens can still tick for a few frames after a jump.
    static void GuardCloseup(ModuleDefinition mod) {
        var textures = mod.GetType("MDPro3.TextureManager");
        var setter = Method(textures,"ResizeCloseup").Body.Instructions
            .Where(i => i.OpCode == OpCodes.Ldftn).Select(i => (MethodReference)i.Operand)
            .Single(m => m.Parameters.Count == 1 && m.Name.StartsWith("<ResizeCloseup>")).Resolve();
        var alive = mod.GetMemberReferences().OfType<MethodReference>().First(m =>
            m.DeclaringType.FullName == "UnityEngine.Object" && m.Name == "op_Inequality");
        var entry = setter.Body.Instructions.First();
        var il = setter.Body.GetILProcessor();
        il.InsertBefore(entry, il.Create(OpCodes.Ldarg_0));
        il.InsertBefore(entry, il.Create(OpCodes.Ldfld, Field(setter.DeclaringType,"renderer")));
        il.InsertBefore(entry, il.Create(OpCodes.Ldnull));
        il.InsertBefore(entry, il.Create(OpCodes.Call, alive));
        il.InsertBefore(entry, il.Create(OpCodes.Brtrue, entry));
        il.InsertBefore(entry, il.Create(OpCodes.Ret));
    }

    static void AddStandby(ModuleDefinition mod, TypeDefinition core, FieldDefinition code) {
        var app = mod.GetTypeReferences().First(t => t.FullName == "UnityEngine.Application").Resolve();
        var audioRef = mod.AssemblyReferences.Single(r => r.Name == "UnityEngine.AudioModule");
        var audio = mod.AssemblyResolver.Resolve(audioRef).MainModule.GetType("UnityEngine.AudioListener");
        var pause = mod.ImportReference(Method(audio, "set_pause"));
        var getRate = mod.ImportReference(Method(app, "get_targetFrameRate"));
        var setRate = mod.ImportReference(Method(app, "set_targetFrameRate"));
        var saved = new FieldDefinition("practiceRate", FieldAttributes.Static, mod.TypeSystem.Int32);
        core.Fields.Add(saved);
        var idle = Flag(core, "practiceIdle");


        var add = Method(core, "AddPackage").Body;
        var il = add.GetILProcessor();
        var entry = add.Instructions.First();
        Action<Instruction> emit = i => il.InsertBefore(entry, i);
        var next = il.Create(OpCodes.Ldarg_1);
        var done = il.Create(OpCodes.Ret);
        emit(il.Create(OpCodes.Ldarg_1));
        emit(il.Create(OpCodes.Ldfld, code));
        emit(il.Create(OpCodes.Ldc_I4, Park));
        emit(il.Create(OpCodes.Bne_Un, next));
        emit(il.Create(OpCodes.Ldsfld, idle));
        emit(il.Create(OpCodes.Brtrue, done));
        emit(il.Create(OpCodes.Call, getRate));
        emit(il.Create(OpCodes.Stsfld, saved));
        emit(il.Create(OpCodes.Ldc_I4, 8));
        emit(il.Create(OpCodes.Call, setRate));
        emit(il.Create(OpCodes.Ldc_I4_1));
        emit(il.Create(OpCodes.Stsfld, idle));
        emit(il.Create(OpCodes.Ldc_I4_1));
        emit(il.Create(OpCodes.Call, pause));
        emit(il.Create(OpCodes.Ret));
        emit(next);
        emit(il.Create(OpCodes.Ldfld, code));
        emit(il.Create(OpCodes.Ldc_I4, Resume));
        emit(il.Create(OpCodes.Bne_Un, entry));
        emit(il.Create(OpCodes.Ldsfld, idle));
        emit(il.Create(OpCodes.Brfalse, done));
        emit(il.Create(OpCodes.Ldsfld, saved));
        emit(il.Create(OpCodes.Call, setRate));
        emit(il.Create(OpCodes.Ldc_I4_0));
        emit(il.Create(OpCodes.Stsfld, idle));
        emit(il.Create(OpCodes.Ldc_I4_0));
        emit(il.Create(OpCodes.Call, pause));
        emit(done);
    }

    // ReloadField discards both processors' chains and ignores the chain tail.
    // Bind each surviving link to the freshly loaded card without activating
    // it again, changing its face, or adding a second entry to the duel log.
    static void RestoreLinks(ModuleDefinition mod, TypeDefinition dispatch, TypeDefinition core,
                             TypeDefinition duel, FieldDefinition code, FieldDefinition restoring,
                             VariableDefinition completed) {
        var log = mod.GetType("MDPro3.Duel.LogMessage");
        var card = mod.GetType("MDPro3.GameCard");
        var gps = mod.GetType("MDPro3.GPS");
        var reset = Method(duel,"ResetState").Body;
        var il = reset.GetILProcessor();
        var dispose = reset.Instructions.Single(i => i.Operand == Method(card,"Dispose"));
        il.InsertBefore(dispose, il.Create(OpCodes.Dup));
        il.InsertBefore(dispose, il.Create(OpCodes.Callvirt, Method(card,"RemoveAllChain")));
        var clear = Method(card,"RemoveAllChain").Body.Instructions.Single(i => i.OpCode == OpCodes.Ldc_R4);
        clear.Operand = 0f;
        var start = reset.Instructions.First();
        il.InsertBefore(start, il.Create(OpCodes.Ldnull));
        il.InsertBefore(start, il.Create(OpCodes.Stsfld, Field(core,"chainSolvingCard")));
        il.InsertBefore(start, il.Create(OpCodes.Ldc_I4_0));
        il.InsertBefore(start, il.Create(OpCodes.Stsfld, Field(core,"chainSolvingIndex")));
        // Retain Unity diagnostics on disk. Only the two duel debug helpers
        // should stop posting developer messages over the practice board.
        foreach (var type in new[]{duel,log}) {
            var debug = Method(type,"LogDebug").Body;
            var cast = debug.Instructions.Single(i => i.Operand is MethodReference &&
                ((MethodReference)i.Operand).FullName == "System.Void MDPro3.MessageManager::Cast(System.String)");
            cast.OpCode = OpCodes.Pop;
            cast.Operand = null;
        }
        var add = Method(duel.NestedTypes.Single(t=>t.Name.StartsWith("<GameMessage_Chaining>")),
                         "MoveNext").Body.Instructions;
        Func<string,MethodReference> append = name => (MethodReference)add.SkipWhile(i=>
            i.Operand != Field(core,name)).First(i=>i.Operand is MethodReference &&
            ((MethodReference)i.Operand).Name=="Add").Operand;
        var logCards = Field(log,"cardsInChain");
        var logSolving = Field(log,"chainSolvingIndex");
        if (logCards.IsPrivate) logCards.IsAssembly = true;
        if (logSolving.IsPrivate) logSolving.IsAssembly = true;
        var body = Method(dispatch,"Process").Body;
        il = body.GetILProcessor();
        var normal = body.Instructions.First();
        Action<Instruction> put = i => il.InsertBefore(normal,i);
        var reader = new VariableDefinition(mod.ImportReference(typeof(BinaryReader)));
        var location = new VariableDefinition(gps);
        var item = new VariableDefinition(card);
        var index = new VariableDefinition(mod.TypeSystem.Int32);
        var state = new VariableDefinition(mod.TypeSystem.Int32);
        var missing = new VariableDefinition(mod.TypeSystem.Boolean);
        foreach (var v in new[]{reader,location,item,index,state,missing}) body.Variables.Add(v);
        Action<string> read = name => {
            put(il.Create(OpCodes.Ldloc,reader));
            put(il.Create(OpCodes.Callvirt,mod.ImportReference(typeof(BinaryReader).GetMethod(name,Type.EmptyTypes))));
        };
        var done = il.Create(OpCodes.Ldloc,completed);
        var link = il.Create(OpCodes.Ldloc,reader);
        put(il.Create(OpCodes.Ldarg_1));
        put(il.Create(OpCodes.Ldfld,code));
        put(il.Create(OpCodes.Ldc_I4,237));
        put(il.Create(OpCodes.Bne_Un,normal));
        put(il.Create(OpCodes.Ldsfld,restoring));
        put(il.Create(OpCodes.Brfalse,done));
        put(il.Create(OpCodes.Ldarg_1));
        put(il.Create(OpCodes.Ldfld,Field(mod.GetType("MDPro3.Package"),"Data")));
        put(il.Create(OpCodes.Ldfld,Field(mod.GetType("MDPro3.BinaryMaster"),"reader")));
        put(il.Create(OpCodes.Stloc,reader));
        read("ReadByte");
        put(il.Create(OpCodes.Stloc,index));
        put(il.Create(OpCodes.Ldloc,index));
        put(il.Create(OpCodes.Brtrue,link));
        read("ReadString");
        put(il.Create(OpCodes.Stsfld,Field(core,"ES_hint")));
        put(il.Create(OpCodes.Br,done));
        put(link);
        put(il.Create(OpCodes.Call,Method(mod.GetType("MDPro3.BinaryExtensions"),"ReadGPS")));
        put(il.Create(OpCodes.Stloc,location));
        put(il.Create(OpCodes.Ldsfld,Field(mod.GetType("MDPro3.Program"),"instance")));
        put(il.Create(OpCodes.Ldfld,Field(mod.GetType("MDPro3.Program"),"ocgcore")));
        put(il.Create(OpCodes.Ldloc,location));
        put(il.Create(OpCodes.Callvirt,Method(core,"GCS_Get")));
        put(il.Create(OpCodes.Stloc,item));
        put(il.Create(OpCodes.Ldloc,item));
        var bind = il.Create(OpCodes.Ldsfld,Field(core,"cardsInChain"));
        put(il.Create(OpCodes.Brtrue,bind));
        // An effect source can disappear before its link resolves. Keep its
        // index with a temporary, off-board card that ChainEnd will release.
        put(il.Create(OpCodes.Ldc_I4_1));
        put(il.Create(OpCodes.Stloc,missing));
        put(il.Create(OpCodes.Ldsfld,Field(mod.GetType("MDPro3.Program"),"instance")));
        put(il.Create(OpCodes.Ldfld,Field(mod.GetType("MDPro3.Program"),"ocgcore")));
        put(il.Create(OpCodes.Newobj,gps.Methods.Single(m=>m.IsConstructor && !m.IsStatic && m.Parameters.Count==0)));
        put(il.Create(OpCodes.Ldc_I4_1));
        put(il.Create(OpCodes.Callvirt,Method(core,"GCS_Create")));
        put(il.Create(OpCodes.Stloc,item));
        put(bind);
        put(il.Create(OpCodes.Ldloc,item));
        put(il.Create(OpCodes.Callvirt,append("cardsInChain")));
        put(il.Create(OpCodes.Ldarg_0));
        put(il.Create(OpCodes.Ldfld,Field(dispatch,"log")));
        put(il.Create(OpCodes.Ldfld,logCards));
        put(il.Create(OpCodes.Ldloc,item));
        put(il.Create(OpCodes.Callvirt,append("cardsInChain")));
        put(il.Create(OpCodes.Ldsfld,Field(core,"codesInChain")));
        read("ReadInt32");
        put(il.Create(OpCodes.Callvirt,append("codesInChain")));
        put(il.Create(OpCodes.Ldsfld,Field(core,"controllerInChain")));
        read("ReadByte");
        put(il.Create(OpCodes.Call,Method(core,"LocalPlayer")));
        put(il.Create(OpCodes.Callvirt,append("controllerInChain")));
        read("ReadByte");
        put(il.Create(OpCodes.Stloc,state));
        put(il.Create(OpCodes.Ldloc,state));
        put(il.Create(OpCodes.Brfalse,done)); // still choosing cost or targets
        var solving = il.Create(OpCodes.Ldloc,state);
        put(il.Create(OpCodes.Ldloc,missing));
        put(il.Create(OpCodes.Brtrue,solving));
        put(il.Create(OpCodes.Ldloc,item));
        put(il.Create(OpCodes.Ldloc,index));
        put(il.Create(OpCodes.Callvirt,Method(card,"AddChain")));
        put(solving);
        put(il.Create(OpCodes.Ldc_I4_2));
        put(il.Create(OpCodes.Bne_Un,done));
        put(il.Create(OpCodes.Ldloc,index));
        put(il.Create(OpCodes.Stsfld,logSolving));
        put(il.Create(OpCodes.Ldloc,index));
        put(il.Create(OpCodes.Stsfld,Field(core,"chainSolvingIndex")));
        put(il.Create(OpCodes.Ldloc,item));
        put(il.Create(OpCodes.Stsfld,Field(core,"chainSolvingCard")));
        put(done);
        put(il.Create(OpCodes.Ret));
    }

    static void Main(string[] args) {
        if (args.Length != 2 || File.Exists(args[1])) throw new ArgumentException("Expected input and new output");
        using (var resolver = new DefaultAssemblyResolver()) {
            resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(args[0])));
            var reader = new ReaderParameters { AssemblyResolver = resolver };
            using (var mod = ModuleDefinition.ReadModule(args[0], reader)) {
                BindPopupFace(mod);
                var core = mod.GetType("MDPro3.Servant.OcgCore");
                var dispatch = mod.GetType("MDPro3.Duel.MessageDispatcher");
                var duel = mod.GetType("MDPro3.Duel.DuelMessage");
                var bg = mod.GetType("MDPro3.Duel.DuelBGManager");
                var tcp = mod.GetType("MDPro3.TcpHelper");
                var code = Field(mod.GetType("MDPro3.Package"), "Function");
                var pending = Flag(dispatch, "practicePending");
                var restoring = Flag(dispatch, "practiceRestoring");
                GuardCloseup(mod);
                AddStandby(mod, core, code);
                var images = mod.GetType("MDPro3.Utility.CardImageLoader");
                CompleteRead(images, "LoadArtAsync", "InternalLoadArtAsync");
                CompleteRead(images, "LoadCardAsync", "InternalLoadCardAsync");
                CompleteRead(mod.GetType("MDPro3.ABLoader"), "InternalLoadProtectorMaterialAsync", "WithCancellation");
                var add = Method(core, "AddPackage").Body;
                var il = add.GetILProcessor();
                var entry = add.Instructions.First();
                Action<Instruction> emit = i => il.InsertBefore(entry, i);
                emit(il.Create(OpCodes.Ldarg_1));
                emit(il.Create(OpCodes.Ldfld, code));
                emit(il.Create(OpCodes.Ldc_I4, Begin));
                emit(il.Create(OpCodes.Bne_Un, entry));
                emit(il.Create(OpCodes.Ldc_I4_1));
                emit(il.Create(OpCodes.Stsfld, pending));

                // Release outstanding selection waits without submitting a game choice.
                var response = Field(dispatch, "playerResponed");
                foreach (var method in duel.Methods.Where(m => m.HasBody && m.Name.StartsWith("<GameMessage_") && m.ReturnType.FullName == "System.Boolean")) {
                    if (method.Body.Instructions.Any(i => i.Operand == response)) {
                        il = method.Body.GetILProcessor();
                        entry = method.Body.Instructions.First();
                        emit(il.Create(OpCodes.Ldsfld, pending));
                        emit(il.Create(OpCodes.Brfalse, entry));
                        emit(il.Create(OpCodes.Ldc_I4_1));
                        emit(il.Create(OpCodes.Ret));
                    }
                }
                var process = Method(dispatch, "Process");
                var completed = new VariableDefinition(process.ReturnType);
                process.Body.Variables.Add(completed);
                process.Body.InitLocals = true;
                il = process.Body.GetILProcessor();
                entry = process.Body.Instructions.First();
                var testEnd = il.Create(OpCodes.Ldarg_1);
                emit(il.Create(OpCodes.Ldarg_1));
                emit(il.Create(OpCodes.Ldfld, code));
                emit(il.Create(OpCodes.Ldc_I4, Begin));
                emit(il.Create(OpCodes.Bne_Un, testEnd));
                emit(il.Create(OpCodes.Ldc_I4_1));
                emit(il.Create(OpCodes.Stsfld, restoring));
                emit(il.Create(OpCodes.Ldc_I4_0));
                emit(il.Create(OpCodes.Stsfld, pending));
                emit(il.Create(OpCodes.Ldnull));
                emit(il.Create(OpCodes.Stsfld, Field(core,"ES_hint")));
                emit(il.Create(OpCodes.Ldarg_0));
                emit(il.Create(OpCodes.Ldfld, Field(dispatch,"duel")));
                emit(il.Create(OpCodes.Ldfld, Field(duel,"duelBGManager")));
                emit(il.Create(OpCodes.Callvirt, Method(bg,"ClearResponse")));
                var program = mod.GetType("MDPro3.Program");
                var popup = mod.GetType("MDPro3.UI.PopupBase");
                var current = Field(core, "currentPopup");
                var instance = Field(program, "instance");
                var ocg = Field(program, "ocgcore");
                var different = mod.GetMemberReferences().OfType<MethodReference>().First(m =>
                    m.DeclaringType.FullName == "UnityEngine.Object" && m.Name == "op_Inequality");
                var done = il.Create(OpCodes.Ldloc, completed);
                Action loadCore = () => {
                    emit(il.Create(OpCodes.Ldsfld, instance));
                    emit(il.Create(OpCodes.Ldfld, ocg));
                };
                loadCore();
                emit(il.Create(OpCodes.Ldfld, current));
                emit(il.Create(OpCodes.Ldnull));
                emit(il.Create(OpCodes.Call, different));
                emit(il.Create(OpCodes.Brfalse, done));
                loadCore();
                emit(il.Create(OpCodes.Ldfld, current));
                emit(il.Create(OpCodes.Ldnull));
                emit(il.Create(OpCodes.Stfld, Field(popup, "whenQuitDo")));
                loadCore();
                emit(il.Create(OpCodes.Ldfld, current));
                emit(il.Create(OpCodes.Callvirt, Method(popup, "Hide")));
                loadCore();
                emit(il.Create(OpCodes.Ldnull));
                emit(il.Create(OpCodes.Stfld, Field(mod.GetType("MDPro3.Servant.Servant"), "returnAction")));
                emit(done);
                emit(il.Create(OpCodes.Ret));
                emit(testEnd);
                emit(il.Create(OpCodes.Ldfld, code));
                emit(il.Create(OpCodes.Ldc_I4, End));
                emit(il.Create(OpCodes.Bne_Un, entry));
                emit(il.Create(OpCodes.Ldc_I4_0));
                emit(il.Create(OpCodes.Stsfld, restoring));
                // A restored chain may have no prior event text in the new scene.
                var hint = Field(core, "ES_hint");
                var acknowledge = il.Create(OpCodes.Call, Method(tcp, "CtosMessage_TimeConfirm"));
                emit(il.Create(OpCodes.Ldsfld, hint));
                emit(il.Create(OpCodes.Call, mod.ImportReference(typeof(string).GetMethod("IsNullOrEmpty"))));
                emit(il.Create(OpCodes.Brfalse, acknowledge));
                emit(il.Create(OpCodes.Ldstr, "当前时点"));
                emit(il.Create(OpCodes.Stsfld, hint));
                emit(acknowledge);
                emit(il.Create(OpCodes.Ldloc, completed));
                emit(il.Create(OpCodes.Ret));
                RestoreLinks(mod, dispatch, core, duel, code, restoring, completed);
                SkipDuringRestore(Method(bg,"ShowPhaseBanner"), restoring);
                SkipDuringRestore(Method(bg,"ShowTurnChangeBanner"), restoring);
                // Keep initial board activation, without the full opening sequence.
                var start = Method(duel.NestedTypes.Single(t => t.Name.StartsWith("<GameMessage_Start>")), "MoveNext");
                var intro = Method(bg, "ShowDecksWithDuelStartTextAsync");
                var showDecks = Method(bg, "ShowDecksAsync");
                start.Body.Instructions.Single(i => i.Operand == intro).Operand = showDecks;
                var reload = Method(duel.NestedTypes.Single(t => t.Name.StartsWith("<GameMessage_ReloadField>")), "MoveNext");
                var alreadyVisible = new MethodDefinition("PracticeDecksVisible", MethodAttributes.Assembly,
                                                         showDecks.ReturnType);
                bg.Methods.Add(alreadyVisible);
                alreadyVisible.Body.InitLocals = true;
                alreadyVisible.Body.Variables.Add(new VariableDefinition(showDecks.ReturnType));
                alreadyVisible.Body.Instructions.Add(Instruction.Create(OpCodes.Ldloc_0));
                alreadyVisible.Body.Instructions.Add(Instruction.Create(OpCodes.Ret));
                reload.Body.Instructions.Single(i => i.Operand == showDecks).Operand = alreadyVisible;
                SkipDuringRestore(Method(mod.GetType("MDPro3.Duel.VoiceMessage"), "Process"), restoring);
                // WaitWhile normally yields one frame per message. The boundary is
                // already synchronized, so drain a snapshot in the same Unity frame.
                var pump = Method(core.NestedTypes.Single(t => t.Name.StartsWith("<ProcessMessage>")), "MoveNext");
                var steps = pump.Body.Instructions;
                var checkQueue = steps.First(i => i.OpCode == OpCodes.Ldsfld && i.Operand == Field(core,"packages"));
                var ready = steps.First(i => i.Operand == Field(bg,"loaded")).Next;
                if (ready.OpCode != OpCodes.Brtrue_S && ready.OpCode != OpCodes.Brtrue)
                    throw new InvalidOperationException("Unrecognized MDPro3 message loop");
                il = pump.Body.GetILProcessor();
                entry = (Instruction)ready.Operand;
                var batch = il.Create(OpCodes.Ldsfld, restoring);
                emit(batch);
                emit(il.Create(OpCodes.Brtrue, checkQueue));
                ready.Operand = batch;
                // Lobby chat can otherwise cover the practice board on a direct join.
                var chat = Method(mod.GetType("MDPro3.UI.ChatPanel"), "Show");
                chat.Body.GetILProcessor().InsertBefore(chat.Body.Instructions.First(), Instruction.Create(OpCodes.Ret));
                // Keep the practice scene alive while the panel handles the recording decision.
                var surrender = Method(core,"ActionSurrender");
                var send = Method(tcp, "CtosMessage_Surrender");
                var sent = surrender.Body.Instructions.Single(i => i.Operand == send);
                surrender.Body.GetILProcessor().InsertAfter(sent, Instruction.Create(OpCodes.Ret));
                PracticeCardFields.Apply(mod, "MDPro3.Duel.YGOSharp.Card");
                mod.Write(args[1]);
            }
        }
    }
}
