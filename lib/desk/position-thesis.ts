import type { Prisma } from "@prisma/client";
import type { PortfolioChoice } from "./portfolio-choice";
import type { portfolioContext } from "./portfolio-context";

export const positionKey = (instrumentId: string, openedAt: string) => `position-thesis:${instrumentId}:${openedAt}:`;
type Context = Awaited<ReturnType<typeof portfolioContext>>;

/** An analytical revision has no path to the executable plan. The immutable
 * entry allocation points to the exact proposal revision accepted for the fill. */
export async function appendPositionReview(tx: Prisma.TransactionClient, bookId: string, shiftId: string, context: Context, choice: PortfolioChoice) {
    const holding = context.holdings.find(h => h.instrumentId === choice.holdingInstrumentId);
    if (!holding) return;
    const prefix = positionKey(holding.instrumentId, holding.openedAt);
    const old = await tx.deskRecord.findFirst({ where: { bookId, kind: "position_review", key: { startsWith: prefix } }, orderBy: { id: "desc" } });
    const prior = old && JSON.parse(old.dataJson);
    const evidenceIds = [...new Set([...choice.hold.evidenceIds, ...choice.exitToCash.evidenceIds, ...choice.rotate.evidenceIds])].sort();
    const bookExposure = JSON.stringify([context.capacity.pendingCommitments, context.holdings.map(h => [h.instrumentId, h.quantity, h.stopPrice, h.targetPrice]).sort()]);
    const fingerprint = JSON.stringify([bookExposure, choice.candidateInstrumentId, choice.choice, evidenceIds, choice.priceEvidenceId, holding.quantity, holding.stopPrice,
        holding.originalExitDeadline, choice.changeCondition, choice.materialChange, choice.reason]);
    if (prior?.fingerprint === fingerprint || (choice.materialChange === "unchanged" && prior?.choice === choice.choice &&
        prior.bookExposure === bookExposure && prior.candidateInstrumentId === choice.candidateInstrumentId && prior.changeCondition === choice.changeCondition &&
        prior.quantity === holding.quantity && prior.stopPrice === holding.stopPrice && prior.originalExitDeadline === holding.originalExitDeadline))
        return { sourceId: old!.id, version: prior.version, reused: true };
    const version = (prior?.version ?? 0) + 1;
    const dataJson = JSON.stringify({ instrumentId: holding.instrumentId, openedAt: holding.openedAt, originalExitDeadline: holding.originalExitDeadline,
        quantity: holding.quantity, stopPrice: holding.stopPrice, bookExposure, candidateInstrumentId: choice.candidateInstrumentId, version, previousSourceId: old?.id ?? null, entry: holding.entrySourceKey,
        choice: choice.choice, reason: choice.reason, changeCondition: choice.changeCondition, materialChange: choice.materialChange ?? choice.reason,
        objection: choice.hold.caseAgainst, forwardCase: choice.forwardCase, evidenceIds, priceEvidenceId: choice.priceEvidenceId, fingerprint });
    const saved = await tx.deskRecord.upsert({ where: { bookId_key: { bookId, key: prefix + version } }, update: {},
        create: { bookId, shiftId, key: prefix + version, kind: "position_review", role: "lead", dataJson } });
    if (saved.dataJson !== dataJson) throw new Error("Position assessment changed concurrently. Read the latest assessment before revising it.");
    return { sourceId: saved.id, version, reused: false };
}
