using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

// Some DIY editors leave unused fields NULL or omit trailing str columns.
// Only adapt the card constructor in the local practice copy of Unity.
static class PracticeCardFields {
    public static void Apply(ModuleDefinition mod, string typeName) {
        var card = mod.GetType(typeName);
        if (card == null) return;
        var ctor = card.Methods.FirstOrDefault(m => m.IsConstructor && m.HasBody &&
            m.Parameters.Count == 1 && m.Parameters[0].ParameterType.FullName == "System.Data.IDataRecord");
        if (ctor == null) return;
        var reader = ctor.Parameters[0].ParameterType;
        var count = new MethodReference("get_FieldCount", mod.TypeSystem.Int32, reader) { HasThis = true };
        // Unity strips IDataRecord.IsDBNull in some builds. Both SQLite readers
        // retain the virtual method on DbDataReader.
        var dbReader = new TypeReference("System.Data.Common", "DbDataReader", mod, reader.Scope);
        var isNull = new MethodReference("IsDBNull", mod.TypeSystem.Boolean, dbReader) { HasThis = true };
        isNull.Parameters.Add(new ParameterDefinition(mod.TypeSystem.Int32));
        var reads = ctor.Body.Instructions.Where(i => i.OpCode == OpCodes.Callvirt)
            .Where(i => ((MethodReference)i.Operand).DeclaringType.FullName == reader.FullName)
            .GroupBy(i => ((MethodReference)i.Operand).Name);
        foreach (var group in reads) {
            if (group.Key != "GetString" && group.Key != "GetInt32" && group.Key != "GetInt64") continue;
            var get = (MethodReference)group.First().Operand;
            var helper = new MethodDefinition("Practice" + get.Name,
                MethodAttributes.Private | MethodAttributes.Static, get.ReturnType);
            helper.Parameters.Add(new ParameterDefinition(reader));
            helper.Parameters.Add(new ParameterDefinition(mod.TypeSystem.Int32));
            card.Methods.Add(helper);
            var il = helper.Body.GetILProcessor();
            var missing = group.Key == "GetString" ? il.Create(OpCodes.Ldstr, "") : il.Create(OpCodes.Ldc_I4_0);
            il.Emit(OpCodes.Ldarg_1);
            il.Emit(OpCodes.Ldarg_0);
            il.Emit(OpCodes.Callvirt, count);
            il.Emit(OpCodes.Bge, missing);
            il.Emit(OpCodes.Ldarg_0);
            il.Emit(OpCodes.Castclass, dbReader);
            il.Emit(OpCodes.Ldarg_1);
            il.Emit(OpCodes.Callvirt, isNull);
            il.Emit(OpCodes.Brtrue, missing);
            il.Emit(OpCodes.Ldarg_0);
            il.Emit(OpCodes.Ldarg_1);
            il.Emit(OpCodes.Callvirt, get);
            il.Emit(OpCodes.Ret);
            il.Append(missing);
            if (group.Key == "GetInt64") il.Emit(OpCodes.Conv_I8);
            il.Emit(OpCodes.Ret);
            foreach (var call in group) {
                call.OpCode = OpCodes.Call;
                call.Operand = helper;
            }
        }
    }
}
