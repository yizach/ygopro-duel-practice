using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

// Compiled against the local Unity version. The patcher imports this method
// into the practice assembly, so no additional runtime DLL is needed.
static class PracticeField {
    public static UnityEngine.Texture2D[] Slice(UnityEngine.Texture2D source) {
        const int width=1024,height=819;
        var textures=new UnityEngine.Texture2D[3];
        var pixels=new UnityEngine.Color32[3][];
        for(int i=0;i<3;i++) pixels[i]=new UnityEngine.Color32[width*height];
        // Keep the original bilinear sample points and transparent borders.
        // Upload each layer in bulk instead of crossing into Unity per write.
        for(int y=0;y<height;y++) {
            float v=(float)y/height;
            for(int x=0;x<width;x++) {
                UnityEngine.Color32 c=source.GetPixelBilinear((float)x/width,v);
                if(c.a<13) c.a=0;
                int layer=x<width*69f/320 ? 0 : x>width*247f/320 ? 2 : 1;
                pixels[layer][y*width+x]=c;
            }
        }
        for(int i=0;i<3;i++) {
            textures[i]=new UnityEngine.Texture2D(width,height);
            textures[i].SetPixels32(pixels[i]);
            textures[i].Apply();
        }
        return textures;
    }
}

// Build the local, offline practice view from the user's Unity client.
// Input is read-only. The original installation is never a write target.
class PracticeView {
    static TypeDefinition core;
    static FieldDefinition Field(string n) {return core.Fields.Single(f=>f.Name==n);}
    static MethodDefinition Method(string n) {return core.Methods.Single(m=>m.Name==n);}
    static void OptimizeField(ModuleDefinition mod) {
        var target=mod.GetType("UIHelper").Methods.Single(m=>m.Name=="sliceField");
        using(var patch=ModuleDefinition.ReadModule(typeof(PracticeView).Assembly.Location)) {
            var slice=patch.GetType("PracticeField").Methods.Single(m=>m.Name=="Slice");
            if(!target.IsStatic || slice.ReturnType.FullName!=target.ReturnType.FullName || target.Parameters.Count!=1 ||
                target.Parameters[0].ParameterType.FullName!=slice.Parameters[0].ParameterType.FullName)
                throw new InvalidOperationException("Unexpected field texture signature");
            var body=new MethodBody(target){InitLocals=true};
            foreach(var v in slice.Body.Variables)
                body.Variables.Add(new VariableDefinition(mod.ImportReference(v.VariableType)));
            foreach(var i in slice.Body.Instructions) {
                if(i.Operand is TypeReference) i.Operand=mod.ImportReference((TypeReference)i.Operand);
                else if(i.Operand is MethodReference) i.Operand=mod.ImportReference((MethodReference)i.Operand);
                else if(i.Operand is FieldReference) i.Operand=mod.ImportReference((FieldReference)i.Operand);
                else if(i.Operand is VariableDefinition) i.Operand=body.Variables[((VariableDefinition)i.Operand).Index];
                else if(i.Operand is ParameterDefinition) i.Operand=target.Parameters[0];
                body.Instructions.Add(i);
            }
            target.Body=body;
        }
    }
    // Snapshot queries may finish synchronously from the texture cache, before
    // the portrait quad exists. Bind on creation too, with no prefab placeholder.
    static void FixPortraits(ModuleDefinition mod) {
        var card=mod.GetType("gameCard");
        var draw=card.Methods.Single(m=>m.Name=="card_verticle_drawing_handler");
        var load=card.Methods.Single(m=>m.Name=="LoadCard");
        var state=card.NestedTypes.Single(t=>t.Name.StartsWith("<LoadCard>"));
        var move=state.Methods.Single(m=>m.Name=="MoveNext");
        var tex=mod.GetType("GameTextureManager").Fields.Single(f=>f.Name=="N");
        var ratio=card.Fields.Single(f=>f.Name=="k_verticle");
        var drawCalls=draw.Body.Instructions.Select(i=>i.Operand).OfType<MethodReference>().ToArray();
        var read=draw.Body.Instructions.First(i=>i.Operand is MethodReference &&
                ((MethodReference)i.Operand).Name=="get_mainTexture");
        var write=drawCalls.First(x=>x.Name=="set_mainTexture");
        var render=draw.Body.GetILProcessor();
        render.InsertBefore(read,render.Create(OpCodes.Dup));
        render.InsertBefore(read,render.Create(OpCodes.Ldsfld,tex));
        render.InsertBefore(read,render.Create(OpCodes.Callvirt,write));
        render.InsertBefore(read,render.Create(OpCodes.Ldarg_0));
        render.InsertBefore(read,render.Create(OpCodes.Call,load));

        // Each LoadCard request owns one revision of a pooled card. An older
        // async continuation must not overwrite a new card or its hidden side.
        var version=new FieldDefinition("practiceImageVersion",FieldAttributes.Assembly,mod.TypeSystem.Int32);
        var ticket=new FieldDefinition("practiceRequestVersion",FieldAttributes.Private,mod.TypeSystem.Int32);
        card.Fields.Add(version);
        state.Fields.Add(ticket);
        var list=move.Body.Instructions;
        var gen=move.Body.GetILProcessor();
        var front=card.Fields.Single(f=>f.Name=="gameObject_face");
        var first=list.Single(i=>i.Operand==front).Previous.Previous;
        var host=move.Body.Variables.Single(v=>v.VariableType.FullName==card.FullName);
        var wrap=state.Fields.Single(f=>f.FieldType.FullName=="UnityEngine.Material");
        var alive=list.Select(i=>i.Operand).OfType<MethodReference>().First(x=>x.Name=="op_Implicit" && x.DeclaringType.FullName=="UnityEngine.Object");
        var stores=list.Where(i=>i.Operand is MethodReference && ((MethodReference)i.Operand).Name=="set_mainTexture").ToArray();
        var complete=stores.Last().Next;
        if(complete.OpCode!=OpCodes.Leave_S && complete.OpCode!=OpCodes.Leave)
            throw new InvalidDataException("Unsupported LoadCard completion");
        // The extra checks can make short branches exceed their signed byte range.
        foreach(var op in list) {
            if(op.OpCode==OpCodes.Brfalse_S)op.OpCode=OpCodes.Brfalse;
            if(op.OpCode==OpCodes.Brtrue_S)op.OpCode=OpCodes.Brtrue;
            if(op.OpCode==OpCodes.Br_S)op.OpCode=OpCodes.Br;
            if(op.OpCode==OpCodes.Leave_S)op.OpCode=OpCodes.Leave;
        }
        Action<Instruction> stamp=i=>gen.InsertBefore(first,i);
        stamp(gen.Create(OpCodes.Ldloc,host));
        stamp(gen.Create(OpCodes.Dup));
        stamp(gen.Create(OpCodes.Ldfld,version));
        stamp(gen.Create(OpCodes.Ldc_I4_1));
        stamp(gen.Create(OpCodes.Add));
        stamp(gen.Create(OpCodes.Stfld,version));
        stamp(gen.Create(OpCodes.Ldarg_0));
        stamp(gen.Create(OpCodes.Ldloc,host));
        stamp(gen.Create(OpCodes.Ldfld,version));
        stamp(gen.Create(OpCodes.Stfld,ticket));
        var results=list.Where(i=>i.Operand is MethodReference && ((MethodReference)i.Operand).Name=="GetResult").ToArray();
        if(results.Length!=2 || stores.Length!=3)throw new InvalidDataException("Unsupported LoadCard layout");
        foreach(var result in results) {
            var resume=result.Next.Next;
            Action<Instruction> check=i=>gen.InsertBefore(resume,i);
            check(gen.Create(OpCodes.Ldarg_0));
            check(gen.Create(OpCodes.Ldfld,ticket));
            check(gen.Create(OpCodes.Ldloc,host));
            check(gen.Create(OpCodes.Ldfld,version));
            check(gen.Create(OpCodes.Bne_Un,complete));
            check(gen.Create(OpCodes.Ldarg_0));
            check(gen.Create(OpCodes.Ldfld,wrap));
            check(gen.Create(OpCodes.Call,alive));
            check(gen.Create(OpCodes.Brfalse,complete));
        }
        // The original aspect calculation may have used the transparent
        // placeholder. Recompute it once the correct portrait actually arrives.
        var after=stores[1].Next;
        var image=stores[1].Previous;
        Action<Instruction> fit=i=>gen.InsertBefore(after,i);
        if(image.OpCode!=OpCodes.Ldloc_2)throw new InvalidDataException("Unknown portrait local");
        fit(gen.Create(OpCodes.Ldloc,host));
        foreach(var dim in new[]{"get_width","get_height"}) {
            fit(gen.Create(OpCodes.Ldloc_2));
            fit(gen.Create(OpCodes.Callvirt,drawCalls.First(x=>x.Name==dim)));
            fit(gen.Create(OpCodes.Conv_R4));
        }
        fit(gen.Create(OpCodes.Div));
        fit(gen.Create(OpCodes.Stfld,ratio));
    }

    static void Main(string[] args) {
        var file=Path.GetFullPath(args[0]);
        var dest=Path.GetFullPath(args[1]);
        if(Path.GetFileName(dest)!="Practice.tmp" || File.Exists(dest)) throw new InvalidOperationException();
        using(var mod=ModuleDefinition.ReadModule(file)) {
            core=mod.GetType("Ocgcore");
            // MSG_START selects the field after construction. Avoid building and
            // immediately discarding a duplicate set of the same three textures.
            var field=mod.GetType("GameField");
            var init=field.Methods.Single(m=>m.IsConstructor && !m.IsStatic);
            var build=init.Body.Instructions.Single(i=>i.Operand is MethodReference && ((MethodReference)i.Operand).Name=="loadNewField");
            build.OpCode=OpCodes.Pop;
            build.Operand=null;
            // A snapshot is consumed immediately, so initialize the table before its first packet.
            var room=mod.GetType("Room");
            var show=room.Methods.Single(m=>m.Name=="showOcgcore");
            var target=room.Methods.Single(m=>m.Name=="showCoreHandler");
            var stream=show.Body.GetILProcessor();
            var delayed=show.Body.Instructions.Single(i=>i.Operand is MethodReference && ((MethodReference)i.Operand).Name=="notGo").Next;
            stream.InsertBefore(delayed,stream.Create(OpCodes.Call,target));
            stream.InsertBefore(delayed,stream.Create(OpCodes.Ret));
            var flag=new FieldDefinition("practiceRestoring",FieldAttributes.Private,mod.TypeSystem.Boolean);
            core.Fields.Add(flag);
            var fieldLoaded=new FieldDefinition("practiceFieldLoaded",FieldAttributes.Private,mod.TypeSystem.Boolean);
            core.Fields.Add(fieldLoaded);
            var code=mod.GetType("Package").Fields.Single(f=>f.Name=="Fuction");
            var add=Method("addPackage");
            var il=add.Body.GetILProcessor();
            var normal=add.Body.Instructions.First();
            var begin=Instruction.Create(OpCodes.Nop);
            var end=Instruction.Create(OpCodes.Nop);
            var done=Instruction.Create(OpCodes.Ret);
            Action<Instruction> put=i=>il.InsertBefore(normal,i);
            Action self=()=>put(il.Create(OpCodes.Ldarg_0));
            Action<int> number=n=>put(il.Create(OpCodes.Ldc_I4,n));
            Action<string> call=n=>{ self();put(il.Create(OpCodes.Call,Method(n))); };
            Action<FieldDefinition,int> set=(f,n)=>{self();number(n);put(il.Create(OpCodes.Stfld,f));};
            Action<int,Instruction> match=(id,label)=>{
                put(il.Create(OpCodes.Ldarg_1));put(il.Create(OpCodes.Ldfld,code));
                number(id);put(il.Create(OpCodes.Beq,label));
            };
            // Exit only the private practice window, after the controller
            // has consumed the replay choice and finished writing the movie.
            var quit=mod.GetMemberReferences().OfType<MethodReference>().Single(m=>
                m.DeclaringType.FullName=="UnityEngine.Application" && m.Name=="Quit" && m.Parameters.Count==0);
            var closeTable=il.Create(OpCodes.Call,quit);
            match(242,closeTable);
            var send=mod.GetType("TcpHelper").Methods.Single(m=>m.Name=="CtosMessage_Chat");
            // Also accept an early panel click while the result is animating.
            foreach(var choice in new[]{"onSaveReplay","onGiveUpReplay"}) {
                var next=il.Create(OpCodes.Nop);
                var dialog=il.Create(OpCodes.Nop);
                put(il.Create(OpCodes.Ldarg_1));put(il.Create(OpCodes.Ldfld,code));
                number(choice=="onSaveReplay"?240:241);put(il.Create(OpCodes.Bne_Un,next));
                self();put(il.Create(OpCodes.Ldfld,Field("winCaculator")));put(il.Create(OpCodes.Brtrue,dialog));
                put(il.Create(OpCodes.Ldstr,choice=="onSaveReplay"?"DP2SAVE ":"DP2CANCEL"));
                put(il.Create(OpCodes.Call,send));put(il.Create(OpCodes.Br,done));
                put(dialog);
                call(choice);put(il.Create(OpCodes.Br,done));put(next);
            }
            match(238,begin);
            self();put(il.Create(OpCodes.Ldfld,flag));put(il.Create(OpCodes.Brfalse,normal));
            match(239,end);
            // A snapshot may move an activated card into a hidden zone. Rebuild
            // its link without setting the face of the destination card.
            var logical=Method("logicalizeMessage").Body;
            var filter=logical.GetILProcessor();
            var firstCard=logical.Instructions.First(i=>i.Operand==Field("cardsInChain"));
            var face=firstCard.Previous.Previous;
            if(!(face.Operand is MethodReference) || ((MethodReference)face.Operand).Name!="set_code")
                throw new InvalidOperationException("Unrecognized chain handler");
            filter.InsertBefore(face,filter.Create(OpCodes.Ldarg_0));
            filter.InsertBefore(face,filter.Create(OpCodes.Ldfld,flag));
            filter.InsertBefore(face,filter.Create(OpCodes.Brfalse,face));
            filter.InsertBefore(face,filter.Create(OpCodes.Pop));
            filter.InsertBefore(face,filter.Create(OpCodes.Pop));
            filter.InsertBefore(face,filter.Create(OpCodes.Br,face.Next));
            var process=il.Create(OpCodes.Nop);
            put(il.Create(OpCodes.Ldarg_1));put(il.Create(OpCodes.Ldfld,code));
            number(237);put(il.Create(OpCodes.Bne_Un,process));
            self();
            put(il.Create(OpCodes.Ldarg_1));
            put(il.Create(OpCodes.Ldfld,mod.GetType("Package").Fields.Single(f=>f.Name=="Data")));
            put(il.Create(OpCodes.Ldfld,mod.GetType("BinaryMaster").Fields.Single(f=>f.Name=="reader")));
            put(il.Create(OpCodes.Callvirt,mod.ImportReference(typeof(BinaryReader).GetMethod("ReadString",Type.EmptyTypes))));
            put(il.Create(OpCodes.Stfld,Field("ES_hint")));
            put(il.Create(OpCodes.Br,done));
            put(process);
            // Apply the complete snapshot on Unity's main thread. Use logical phase/turn
            // updates, without replaying phase banners or previous player inputs.
            self();put(il.Create(OpCodes.Ldarg_1));put(il.Create(OpCodes.Call,Method("logicalizeMessage")));
            var start=il.Create(OpCodes.Ldarg_0);
            match(4,start);
            put(il.Create(OpCodes.Br,done));
            // New games always reset the seat and rules above. Only build the
            // practice room's field textures once during its lifetime.
            put(start);put(il.Create(OpCodes.Ldfld,fieldLoaded));put(il.Create(OpCodes.Brtrue,done));
            set(fieldLoaded,1);
            self();put(il.Create(OpCodes.Ldarg_1));put(il.Create(OpCodes.Call,Method("practicalizeMessage")));
            put(il.Create(OpCodes.Br,done));
            put(begin);
            set(flag,1);
            set(Field("paused"),0);
            set(Field("MessageBeginTime"),0);
            set(Field("currentMessageIndex"),-1);
            set(Field("result"),0);
            set(Field("theWorldIndex"),0);
            var reset=Method("show").Body.Instructions;
            foreach(string n in new[]{"keys","sideReference","confirmedCards"}) {
                var collection=reset.Single(i=>i.Operand==Field(n) && i.Next.Operand is MethodReference && ((MethodReference)i.Next.Operand).Name=="Clear");
                self();put(il.Create(OpCodes.Ldfld,Field(n)));put(il.Create(OpCodes.Callvirt,(MethodReference)collection.Next.Operand));
            }
            var clear=Method("flushPackages").Body.Instructions.Select(x=>x.Operand as MethodReference).First(r=>r!=null && r.Name=="Clear");
            foreach(string n in new[]{"Packages","Packages_ALL"}) {
                self();put(il.Create(OpCodes.Ldfld,Field(n)));put(il.Create(OpCodes.Callvirt,clear));
            }
            call("clearResponse");
            call("clearChainEnd");
            call("logicalClearChain");
            call("hideCaculator");
            put(il.Create(OpCodes.Br,done));
            put(end);
            set(flag,0);set(Field("MessageBeginTime"),0);
            self();number(1);put(il.Create(OpCodes.Call,Method("realize")));
            call("toDefaultHint");
            put(il.Create(OpCodes.Br,done));
            put(closeTable);
            put(done);
            // Return the result dialog's filename to the local practice controller.
            // It records the committed timeline, excluding any preview or discarded lines.
            var save=Method("onSaveReplay");
            var getName=save.Body.Instructions.Select(i=>i.Operand as MethodReference).First(r=>r!=null && r.Name=="get_value");
            var win=Field("winCaculator");
            var input=win.FieldType.Resolve().Fields.Single(f=>f.Name=="input");
            foreach(var m in new[]{save,Method("onGiveUpReplay")}) {
                m.Body=new MethodBody(m);
                var b=m.Body.GetILProcessor();
                if(m==save) {
                    b.Emit(OpCodes.Ldstr,"DP2SAVE ");
                    b.Emit(OpCodes.Ldarg_0);b.Emit(OpCodes.Ldfld,win);
                    b.Emit(OpCodes.Ldfld,input);b.Emit(OpCodes.Callvirt,getName);
                    b.Emit(OpCodes.Call,mod.ImportReference(typeof(string).GetMethod("Concat",new Type[]{typeof(string),typeof(string)})));
                } else b.Emit(OpCodes.Ldstr,"DP2CANCEL");
                b.Emit(OpCodes.Call,send);
                b.Emit(OpCodes.Ldarg_0);b.Emit(OpCodes.Call,Method("hideCaculator"));
                b.Emit(OpCodes.Ret);
            }
            OptimizeField(mod);
            FixPortraits(mod);
            PracticeCardFields.Apply(mod, "YGOSharp.Card");
            mod.Write(dest);
        }
    }
}

