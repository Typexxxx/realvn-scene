import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

function notify(severity, summary, detail) {
    app.extensionManager.toast.add({ severity, summary, detail, life: 5000 });
}

function requiredNode(output, link, expected) {
    const node = Array.isArray(link) ? output[String(link[0])] : null;
    if (!node || node.class_type !== expected) throw new Error(`Connect ${expected} to the AI branch.`);
    return node;
}

app.registerExtension({
    name: "SceneMemory.SceneControls",
    nodeCreated(node) {
        if (node.comfyClass !== "SceneMemoryPromptSource") return;
        const value = name => node.widgets.find(widget => widget.name === name)?.value;
        node.addWidget("button", "Open durable scene batches", null, () => {
            const planner = app.graph._nodes.find(item => item.comfyClass === "SceneMemoryPlanScene");
            const settings = new URLSearchParams({
                mode: value("source") === "AI" ? "AI" : "Jinja2",
                family: value("profile"),
                count: value("scene_count"),
                profile: planner?.widgets.find(widget => widget.name === "locked_profile")?.value ?? "",
                limit: planner?.widgets.find(widget => widget.name === "max_loras")?.value ?? "5",
            });
            window.open("/scene-memory/batches?" + settings, "_blank", "noopener");
        }, { serialize: false });
        let submitting = false;
        const guard = handler => async () => {
            if (submitting) return;
            const count = Number(value("scene_count"));
            if (!Number.isInteger(count) || count < 1 || count > 100) {
                notify("warn", "Scene count must be 1–100");
                return;
            }
            submitting = true;
            try {
                await handler(count);
            } catch (error) {
                notify("error", "Could not queue scenes", error.message);
            } finally {
                submitting = false;
            }
        };

        node.addWidget("button", "Queue scenes + render", null, guard(async count => {
            await app.queuePrompt(0, count);
        }), { serialize: false });

        node.addWidget("button", "Render last AI batch", null, guard(async () => {
            const response = await api.fetchApi("/scene-memory/last-writer-batch?" + new URLSearchParams({profile: value("profile")}));
            if (!response.ok) throw new Error("Could not read the saved batch.");
            const { receipts } = await response.json();
            if (!receipts.length) {
                notify("warn", "No saved batch", "Use Write AI catalog only first.");
                return;
            }
            if (app.processingQueue) throw new Error("Wait for ComfyUI to finish submitting the current queue.");
            const widget = node.widgets.find(widget => widget.name === "saved_receipt");
            if (!widget) throw new Error("Reload the workflow to activate saved batch rendering.");
            const saved = widget.value;
            const beforeQueued = widget.beforeQueued;
            let i = 0;
            widget.beforeQueued = function (options) {
                beforeQueued?.call(this, options);
                this.value = receipts[i++] ?? saved;
            };
            try {
                await app.queuePrompt(0, receipts.length);
            } finally {
                widget.beforeQueued = beforeQueued;
                widget.value = saved;
                node.setDirtyCanvas(true, true);
            }
        }), { serialize: false });

        node.addWidget("button", "Write AI catalog only", null, guard(async count => {
            if (value("source") !== "AI") {
                notify("warn", "Select AI to write new scenes", "Jinja2 uses the saved catalog and keeps Ollama off.");
                return;
            }
            const { output } = await app.graphToPrompt();
            const source = output[String(node.id)];
            if (!source) throw new Error("Scene Source is missing from this workflow.");
            const record = requiredNode(output, source.inputs.ai, "SceneMemoryRecordWhenUsed");
            const writer = requiredNode(output, record.inputs.response, "SceneMemoryOllama");
            const brief = requiredNode(output, writer.inputs.writer_brief, "SceneMemoryBrief");
            const { model, seed, device, residency, context_tokens } = writer.inputs;
            const writerNode = app.graph.getNodeById(record.inputs.response[0]);
            const control = writerNode?.widgets?.find(widget => widget.name === "control_after_generate")?.value;
            const result = await api.queuePrompt(0, { output: { "1": {
                class_type: "SceneMemoryCatalogBatch",
                inputs: {
                    ...brief.inputs, model, device, residency, context_tokens,
                    seed: control === "randomize" && typeof crypto.getRandomValues === "function"
                        ? crypto.getRandomValues(new Uint32Array(1))[0] : seed,
                    learning: record.inputs.learning,
                    scene_count: count,
                    remix_chance: source.inputs.remix_chance,
                    max_swaps: source.inputs.max_swaps,
                },
                _meta: { title: `Write ${count} AI scenes to the Jinja catalog` },
            } } });
            if (result.prompt_id) notify("success", `Queued ${count} AI scenes`, "Progress appears in the queue. Each response is saved as it arrives.");
        }), { serialize: false });
    },
});
