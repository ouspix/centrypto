"use client"

import { useRef, useState } from 'react'
import { Plus, SlidersHorizontal } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Toggle } from '@/components/ui/toggle'
import {
    INDICATOR_DEFAULTS, INDICATOR_NAMES, MAX_INDICATOR_PERIOD, indicatorLabel, validIndicator,
    type ChartIndicator, type IndicatorKind, type IndicatorOptions,
} from '@/lib/chart-indicators'

const triggerClass = 'inline-grid h-8 w-8 shrink-0 place-items-center rounded-md border border-slate-800 text-slate-400 hover:bg-slate-800 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500'
const popoverClass = 'z-[60] max-h-[var(--radix-popover-content-available-height)] max-w-[calc(100vw-1.5rem)] overflow-y-auto border-slate-700 bg-slate-950'
const fieldClass = 'h-8 w-full rounded-md border border-slate-700 bg-slate-900 px-2 text-sm text-slate-100'

function NumberField({ label, value, onChange, min = 1, max = MAX_INDICATOR_PERIOD, step = 1 }: {
    label: string; value: number; onChange: (value: number) => void; min?: number; max?: number; step?: number | 'any'
}) {
    return (
        <label className="grid gap-1">
            <span>{label}</span>
            <input className={fieldClass} type="number" required min={min} max={max} step={step}
                value={Number.isNaN(value) ? '' : value} onChange={event => onChange(event.target.valueAsNumber)} />
        </label>
    )
}

function ColorField({ label, value, onChange }: {
    label: string; value: string; onChange: (value: string) => void
}) {
    return (
        <label className="flex items-center justify-between gap-2">
            <span>{label}</span>
            <input className="h-7 w-12 cursor-pointer rounded border border-slate-700 bg-slate-900 p-0.5"
                type="color" value={value} onChange={event => onChange(event.target.value)} />
        </label>
    )
}

function IndicatorEditor({ value, onSave, onRemove }: {
    value?: ChartIndicator
    onSave: (options: IndicatorOptions) => void
    onRemove?: () => void
}) {
    const [draft, setDraft] = useState<IndicatorOptions>(value ?? INDICATOR_DEFAULTS.sma)
    const invalidMacd = draft.kind === 'macd' && draft.slowPeriod > 0 && draft.slowPeriod <= draft.period
    return (
        <form className="space-y-3 text-xs text-slate-300" onSubmit={event => {
            event.preventDefault()
            if (validIndicator(draft)) onSave(draft)
        }}>
            <label className="grid gap-1">
                <span>Indicator</span>
                <select className={fieldClass} value={draft.kind} onChange={event =>
                    setDraft(INDICATOR_DEFAULTS[event.target.value as IndicatorKind])
                }>
                    {Object.entries(INDICATOR_NAMES).map(([kind, name]) =>
                        <option key={kind} value={kind}>{name}</option>
                    )}
                </select>
            </label>

            {draft.kind !== 'volume' && (
                <div className={draft.kind === 'bb' || draft.kind === 'macd' ? 'grid grid-cols-2 gap-2' : undefined}>
                    <NumberField label={draft.kind === 'macd' ? 'Fast period' : 'Period (bars)'} value={draft.period}
                        onChange={period => setDraft({ ...draft, period })} />
                    {draft.kind === 'bb' && (
                        <NumberField label="Std. deviations" value={draft.deviations} min={0.1} max={10} step="any"
                            onChange={deviations => setDraft({ ...draft, deviations })} />
                    )}
                    {draft.kind === 'macd' && (
                        <>
                            <NumberField label="Slow period" value={draft.slowPeriod}
                                onChange={slowPeriod => setDraft({ ...draft, slowPeriod })} />
                            <NumberField label="Signal period" value={draft.signalPeriod}
                                onChange={signalPeriod => setDraft({ ...draft, signalPeriod })} />
                        </>
                    )}
                </div>
            )}
            {invalidMacd && <p className="text-rose-400">Slow period must be greater than fast period.</p>}

            <div className="space-y-2">
                {draft.kind === 'volume' && (
                    <label className="flex items-center gap-2">
                        <input type="checkbox" checked={draft.byDirection} onChange={event =>
                            setDraft({ ...draft, byDirection: event.target.checked })
                        } />
                        Color by candle direction
                    </label>
                )}
                {(draft.kind !== 'volume' || !draft.byDirection) && (
                    <ColorField label={draft.kind === 'bb' ? 'Middle line color' : draft.kind === 'volume' ? 'Bar color' : 'Line color'}
                        value={draft.color} onChange={color => setDraft({ ...draft, color })} />
                )}
                {draft.kind === 'bb' && (
                    <>
                        <ColorField label="Upper band color" value={draft.upperColor}
                            onChange={upperColor => setDraft({ ...draft, upperColor })} />
                        <ColorField label="Lower band color" value={draft.lowerColor}
                            onChange={lowerColor => setDraft({ ...draft, lowerColor })} />
                    </>
                )}
                {draft.kind === 'macd' && (
                    <>
                        <ColorField label="Signal line color" value={draft.signalColor}
                            onChange={signalColor => setDraft({ ...draft, signalColor })} />
                        <ColorField label="Histogram color" value={draft.histogramColor}
                            onChange={histogramColor => setDraft({ ...draft, histogramColor })} />
                    </>
                )}
            </div>

            {draft.kind === 'rsi' && (
                <fieldset className="space-y-2 rounded-md border border-slate-800 px-2.5 pb-2.5">
                    <legend className="px-1 font-medium">RSI levels</legend>
                    <div className="grid grid-cols-2 gap-2">
                        <NumberField label="Lower level" value={draft.lowerLevel} min={0} max={100} step="any"
                            onChange={lowerLevel => setDraft({ ...draft, lowerLevel })} />
                        <NumberField label="Upper level" value={draft.upperLevel} min={0} max={100} step="any"
                            onChange={upperLevel => setDraft({ ...draft, upperLevel })} />
                    </div>
                    {draft.lowerLevel >= draft.upperLevel && (
                        <p className="text-rose-400">Lower level must be below upper level.</p>
                    )}
                    <ColorField label="Lower level color" value={draft.lowerColor}
                        onChange={lowerColor => setDraft({ ...draft, lowerColor })} />
                    <ColorField label="Upper level color" value={draft.upperColor}
                        onChange={upperColor => setDraft({ ...draft, upperColor })} />
                </fieldset>
            )}

            <div className="flex items-center justify-end gap-2 border-t border-slate-800 pt-3">
                {onRemove && (
                    <Button type="button" variant="ghost" size="sm" className="mr-auto text-rose-400 hover:text-rose-300" onClick={onRemove}>
                        Remove
                    </Button>
                )}
                <Button type="submit" variant="secondary" size="sm" disabled={!validIndicator(draft)}>{value ? 'Save' : 'Add'}</Button>
            </div>
        </form>
    )
}

export function ChartIndicatorControls({ indicators, onChange }: {
    indicators: ChartIndicator[]
    onChange: (indicators: ChartIndicator[]) => void
}) {
    const [editing, setEditing] = useState<number | 'add' | null>(null)
    const addButton = useRef<HTMLButtonElement>(null)
    const savedEditor = (id: number, edit: IndicatorOptions) => {
        onChange(indicators.map(indicator => indicator.id === id ? { ...edit, id, visible: indicator.visible } : indicator))
        setEditing(null)
    }

    return (
        <div role="group" aria-label="Chart indicators" className="flex min-w-0 flex-wrap items-center gap-1.5">
            {indicators.map(indicator => {
                const label = indicatorLabel(indicator)
                return (
                    <div key={indicator.id} className="inline-flex h-8 items-stretch rounded-md border border-slate-800 bg-slate-950/50">
                        <Toggle pressed={indicator.visible} size="sm"
                            className="h-full gap-1.5 rounded-r-none px-2 text-xs text-slate-400 hover:bg-slate-800 hover:text-white data-[state=on]:bg-slate-800 data-[state=on]:text-slate-100"
                            onPressedChange={visible => onChange(indicators.map(item =>
                                item.id === indicator.id ? { ...item, visible } : item
                            ))}>
                            <span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ backgroundColor: indicator.color }} />
                            {label}
                        </Toggle>
                        <Popover open={editing === indicator.id} onOpenChange={open => setEditing(open ? indicator.id : null)}>
                            <PopoverTrigger asChild>
                                <button type="button" aria-label={`Edit ${label}`} title={`Edit ${label}`}
                                    className="grid w-7 place-items-center rounded-r-md border-l border-slate-800 text-slate-400 hover:bg-slate-800 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500">
                                    <SlidersHorizontal aria-hidden="true" size={12} />
                                </button>
                            </PopoverTrigger>
                            <PopoverContent aria-label={`Edit ${label}`} align="end" collisionPadding={12} className={popoverClass}>
                                <IndicatorEditor value={indicator} onSave={edit => savedEditor(indicator.id, edit)} onRemove={() => {
                                    onChange(indicators.filter(item => item.id !== indicator.id))
                                    setEditing(null)
                                    addButton.current?.focus()
                                }} />
                            </PopoverContent>
                        </Popover>
                    </div>
                )
            })}
            <Popover open={editing === 'add'} onOpenChange={open => setEditing(open ? 'add' : null)}>
                <PopoverTrigger asChild>
                    <button ref={addButton} type="button" aria-label="Add indicator" title="Add indicator" className={triggerClass}>
                        <Plus aria-hidden="true" size={16} />
                    </button>
                </PopoverTrigger>
                <PopoverContent aria-label="Add indicator" align="end" collisionPadding={12} className={popoverClass}>
                    <IndicatorEditor onSave={options => {
                        const id = Math.max(0, ...indicators.map(indicator => indicator.id)) + 1
                        onChange([...indicators, { ...options, id, visible: true }])
                        setEditing(null)
                    }} />
                </PopoverContent>
            </Popover>
        </div>
    )
}
