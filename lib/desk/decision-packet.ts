import type { PrismaClient } from "@prisma/client";
import { saveDeskArtifact } from "./artifacts";
import { record } from "./books";
import type { DeskRole } from "./roles";

export type PacketEvent = { threadId: string; sequence: number; role: DeskRole; kind: "opening" | "tool" | "compaction" | "decision"; value: Record<string, unknown> };

/** Store the delivered representation separately from full source artifacts. */
export async function captureDeskPacket(db: PrismaClient, bookId: string, shiftId: string, event: PacketEvent) {
    const artifact = await saveDeskArtifact(db, bookId, "model_packet", event.value);
    await record(db, bookId, shiftId, `packet:${event.threadId}:${event.sequence}`, "model_packet", event.role,
        { threadId: event.threadId, sequence: event.sequence, kind: event.kind, ...artifact });
}
