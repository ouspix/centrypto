// @vitest-environment node
import { PassThrough, Writable } from "node:stream";
import { EventEmitter } from "node:events";
import { expect, it, vi } from "vitest";
import { codexDeskTransport, deskModelJson } from "@/lib/desk/runtime";
import type { PacketEvent } from "@/lib/desk/decision-packet";

const wire = vi.hoisted(() => ({ input:"", tools:[] as any[], deliveries:[] as any[] }));
vi.mock("@/lib/desk/token-usage", () => ({ deskModel:"fixture-model", deskTriageModel:"triage", beginTokenMeter:async()=>({finish:async()=>{}}) }));
vi.mock("node:child_process", async original => {
    const actual = await original<typeof import("node:child_process")>();
    const execFile: any = () => {};
    execFile[Symbol.for("nodejs.util.promisify.custom")] = async () => ({stdout:"codex-cli 0.166.0"});
    return { ...actual, execFile, spawn: () => {
        const child = new EventEmitter() as any;
        child.stdout = new PassThrough(); child.stderr = new PassThrough(); child.kill = () => {};
        const send = (msg: unknown) => child.stdout.write(JSON.stringify(msg) + "\n");
        const ids = { threadId:"fixture-thread", turnId:"turn" };
        child.stdin = new Writable({write(chunk, _, cb) {
            const q = JSON.parse(chunk.toString()); cb();
            setImmediate(() => {
                if (q.method === "initialize" || q.method === "config/read") send({id:q.id,result:{config:{}}});
                if (q.method === "thread/start") { wire.tools=q.params.dynamicTools; send({id:q.id,result:{thread:{id:ids.threadId},model:"fixture-model",modelProvider:"openai"}}); }
                if (q.method === "turn/start") {
                    wire.input=q.params.input[0].text;
                    send({id:q.id,result:{turn:{id:ids.turnId}}});
                    send({method:"turn/started",params:{...ids,turn:{id:ids.turnId}}});
                    send({method:"item/completed",params:{...ids,item:{type:"contextCompaction"}}});
                    send({method:"item/tool/call",id:91,params:{...ids,tool:"source",callId:"call",arguments:{}}});
                }
                if (q.id===91 && q.result) {
                    wire.deliveries.push(q.result.contentItems);
                    send({method:"item/completed",params:{...ids,item:{type:"agentMessage",text:"journal"}}});
                    send({method:"turn/completed",params:{...ids,turn:{id:ids.turnId,status:"completed"}}});
                }
            });
        }});
        return child;
    }};
});

it("captures exactly the opening, truncated wire response and restored historical evidence with a compaction marker", async () => {
    const packets: PacketEvent[] = [];
    const input=deskModelJson({ candidateHistory:[{instrumentId:"mainnet:perp:W",sources:[{sourceId:17,basis:"Adverse research",limit:"Different conditions"}]}] });
    const result=await codexDeskTransport({role:"lead",shiftId:"fixture",instructions:"Review",schema:{type:"string"},input,effort:"high",
        tools:[{name:"source",description:"Frozen evidence",access:"read",inputSchema:{type:"object"},run:async()=>({privateKey:"PRIVATE_MARKER",body:"x".repeat(50000)})}],
        capture:async p=>{ packets.push(p); }});
    expect(result).toBe("journal");
    expect(packets.map(p=>p.kind)).toEqual(["opening","compaction","tool","decision"]);
    expect(packets[0].value.input).toBe(wire.input);
    expect(packets[0].value).toMatchObject({model:"fixture-model",protocol:"0.166.0",effort:"high",tools:[{name:wire.tools[0].name,inputSchema:wire.tools[0].inputSchema}]});
    expect(packets[2].value.contentItems).toEqual(wire.deliveries[0]);
    expect(JSON.parse(wire.deliveries[0][0].text).truncated).toBe(true);
    expect(wire.deliveries[0][1].text).toContain("Adverse research");
    expect(JSON.stringify(packets)).not.toContain("PRIVATE_MARKER");
});
