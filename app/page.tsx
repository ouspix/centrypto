import Link from "next/link";
import { LeftNavigation } from "@/components/LeftNavigation";
import { TopHeader } from "@/components/TopHeader";
import { HyperliquidFeed } from "@/components/HyperliquidFeed";
import { ChartAndPortfolio } from "@/components/ChartAndPortfolio";
import { TradingAndRisk } from "@/components/TradingAndRisk";
import { NewsIntelligencePanel } from "@/components/NewsIntelligencePanel";
import { AdvancedIndicators } from "@/components/AdvancedIndicators";



export default function Home() {
  return (
    <div className="min-h-screen w-full text-slate-100">
      {/* Left Navigation */}
      <LeftNavigation />

      {/* Top Header */}
      <TopHeader />

      {/* Main Content Area - offset by left nav and top header */}
      <div className="ml-20 mt-16 min-h-[calc(100vh-4rem)] xl:mr-[400px]">
        <div className="flex min-w-0 flex-col gap-4 p-2 sm:p-4 md:p-6">
          {/* Center Workspace */}
          <div className="min-w-0 flex-1 space-y-4">
            <Link href="/desk" className="inline-flex rounded-md border border-cyan-800 bg-slate-900 px-3 py-2 text-sm font-semibold text-cyan-200 hover:bg-slate-800">Open trading desk →</Link>
            <ChartAndPortfolio />

            {/* Market Feed & Data */}
            <div className="grid auto-rows-fr grid-cols-1 gap-4 lg:grid-cols-2">
              <HyperliquidFeed />
              {/* The feed sets the row height, including when the panels stack. */}
              <div className="min-w-0 [contain:size]">
                <NewsIntelligencePanel />
              </div>
            </div>
          </div>

          {/* Keep trading controls alongside the chart when the workspace is wide enough. */}
          <aside className="flex w-full flex-col overflow-hidden rounded-lg border border-slate-800 bg-slate-950 xl:fixed xl:inset-y-0 xl:right-0 xl:top-16 xl:z-50 xl:w-[400px] xl:rounded-none xl:border-y-0 xl:border-r-0">
            <TradingAndRisk className="h-full" />
          </aside>
        </div>
      </div>
    </div>
  );
}
