import { startCollectorWorker } from "@/services/CollectorRunner";

console.log("Starting Market Data Collector...");
console.log("Starting mainnet collector with startup backfill.");

startCollectorWorker(false);

process.on("SIGINT", () => {
    console.log("Stopping collector...");
    process.exit(0);
});

process.on("SIGTERM", () => {
    console.log("Stopping collector...");
    process.exit(0);
});
