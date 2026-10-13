import { spawn } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

export default function (pi: ExtensionAPI) {
  pi.registerTool({
    name: "protein_memory",
    label: "Protein memory",
    description:
      "EverOS-backed protein evidence; remember, recall, get, sync, status, manage, checkpoint, context, maintain, evolve, consult or export_skill. input is a JSON object: remember requires content, " +
      "with optional target, conditions, outcome, sources, sequence, structure_path; " +
      "recall accepts query, mode (text/sequence/structure), target, conditions, sequence, structure_path, top_k; " +
      "evolve accepts action plus flattened operation fields; consult requires target, conditions, intervention and evaluation; optional retrieval selects sequence/structure evidence and design_context describes the proposed change; export_skill requires memory_id. get requires memory_id. Cite returned IDs and check conditions. Similarity is not binding evidence.",
    parameters: Type.Object({
      operation: Type.Union([
        Type.Literal("remember"),
        Type.Literal("recall"),
        Type.Literal("get"),
        Type.Literal("sync"),
        Type.Literal("status"),
        Type.Literal("manage"),
        Type.Literal("checkpoint"),
        Type.Literal("context"),
        Type.Literal("maintain"),
        Type.Literal("evolve"),
        Type.Literal("consult"),
        Type.Literal("export_skill"),
      ]),
      input: Type.Record(Type.String(), Type.Unknown()),
    }),
    async execute(_id, params, signal) {
      const python = process.env.PROTEIN_MEMORY_PYTHON || "python3";
      const result = await new Promise<string>((resolve, reject) => {
        const child = spawn(
          python,
          ["-m", "protein_memory", params.operation],
          {
            stdio: ["pipe", "pipe", "pipe"],
            env: process.env,
            signal,
          },
        );
        let out = "";
        let err = "";
        const timer = setTimeout(() => child.kill("SIGKILL"), 750_000);
        child.stdout.on("data", (data) => {
          out += data;
        });
        child.stderr.on("data", (data) => {
          err = (err + data).slice(-4000);
        });
        child.stdin.on("error", () => {});
        child.on("error", (error) => {
          clearTimeout(timer);
          reject(error);
        });
        child.on("close", (code) => {
          clearTimeout(timer);
          if (code !== 0)
            reject(new Error(err || `protein-memory exited with ${code}`));
          else resolve(out);
        });
        child.stdin.end(JSON.stringify(params.input));
      });
      return {
        content: [{ type: "text", text: result }],
        details: JSON.parse(result),
      };
    },
  });
}
