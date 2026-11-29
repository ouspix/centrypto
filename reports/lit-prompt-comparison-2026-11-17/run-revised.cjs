const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const Ajv = require('ajv');
const { codexDeskTransport } = require('./isolated-runtime.cjs');
const hash = value => createHash('sha256').update(value).digest('hex');
const read = name => fs.readFile(path.join(__dirname, name), 'utf8');
const save = (name, value) => fs.writeFile(path.join(__dirname, name), JSON.stringify(value, null, 2), { mode: 0o600, flag: 'wx' });
const schema = {
    type: 'object', additionalProperties: false,
    required: ['decision', 'testResult', 'decisiveEvidence', 'strongestCounterargument', 'payoff', 'decisionBoundary'],
    properties: {
        decision: { type: 'string', enum: ['pass', 'wait', 'would_enter'] },
        testResult: { type: 'string' }, decisiveEvidence: { type: 'string' },
        strongestCounterargument: { type: 'string' }, payoff: { type: 'string' },
        decisionBoundary: { type: 'string' }
    }
};

function archivedAnswer(snapshot, name, args) {
    const history = snapshot.observations.find(o => o.name === 'market_history');
    const plan = snapshot.observations.find(o => o.name === 'trade_plan');
    if (name === 'trade_plan' && args.proposalKey === plan.args.proposalKey) return { source: 'recorded', result: plan.result };
    if (name === 'read_trade_proposals') return { source: 'recorded_projection', result: { proposals: [plan.result.proposal], coverage: 'Only the proposal attached to this historical review is available.' } };
    if (name === 'allocation_context') return { source: 'recorded', result: snapshot.allocation };
    if (name === 'market_history' && args.instrumentId === history.args.instrumentId &&
        args.interval === history.args.interval && Date.parse(args.since) === Date.parse(history.args.since) &&
        (args.decisionLevels === undefined || JSON.stringify(args.decisionLevels) === JSON.stringify(history.args.decisionLevels))) {
        return { source: 'recorded', result: history.result };
    }
    if (name === 'order_book' && args.instrumentId === history.args.instrumentId) {
        return { source: 'recorded_projection', result: history.result.current };
    }
    return { source: 'unavailable', result: { status: 'historical_data_unavailable', tool: name,
        reason: 'No saved response matches this historical request. Current data is unavailable in this replay.',
        recordedQueries: snapshot.input.historicalCoverage } };
}

(async () => {
    const snapshot = JSON.parse(await read('snapshot.json'));
    const manifest = JSON.parse(await read('manifest.json'));
    const previous = JSON.parse(await read('simplified-result.json'));
    const prompt = await read('revised-production-prompt.txt');
    const common = await read('replay-instructions.txt');
    const instructions = prompt + '\n\n' + common;
    assert.equal(hash(JSON.stringify(snapshot.input)), previous.inputSha256);
    assert.notEqual(hash(instructions), previous.promptSha256);
    assert.equal(hash(JSON.stringify(snapshot.definitions)), manifest.toolDefinitionsSha256);
    const label = 'revised-medium';
    const calls = [];
    const tools = snapshot.definitions.map(definition => ({ ...definition, access: 'read', run: async args => {
        const response = archivedAnswer(snapshot, definition.name, args);
        calls.push({ tool: definition.name, args, source: response.source });
        console.log(JSON.stringify({ run: label, tool: definition.name, source: response.source }));
        return response.result;
    } }));
    const metadata = { label, model: 'gpt-6.1-sol', effort: 'medium', inputSha256: previous.inputSha256,
        promptSha256: hash(instructions), toolDefinitionsSha256: manifest.toolDefinitionsSha256,
        runtimeBundleSha256: hash(await fs.readFile(path.join(__dirname, 'isolated-runtime.cjs'))),
        comparison: 'Revised production lead prompt, same frozen input, output schema, tool definitions, archive dispatch and runtime bundle as the prior experiments. Medium effort.',
        startedAt: new Date().toISOString() };
    await save(label + '-manifest.json', metadata);
    console.log(JSON.stringify({ started: true, ...metadata }));
    const started = Date.now();
    try {
        const raw = await codexDeskTransport({ role: 'lead', shiftId: 'offline-prompt-test-' + label, effort: 'medium',
            instructions, input: JSON.stringify(snapshot.input), tools, schema, signal: AbortSignal.timeout(240000) });
        const answer = JSON.parse(raw);
        const ajv = new Ajv();
        if (!ajv.validate(schema, answer)) throw new Error(ajv.errorsText());
        const meter = globalThis.__offlineMeters.find(m => m.shiftId === 'offline-prompt-test-' + label);
        const result = { ...metadata, elapsedMs: Date.now() - started, calls, answer, usage: meter?.usage };
        await save(label + '-result.json', result);
        console.log(JSON.stringify(result));
    } catch (error) {
        await save(label + '-error.json', { label, error: error.message, elapsedMs: Date.now() - started, calls });
        throw error;
    }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
