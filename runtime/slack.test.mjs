import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtemp, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { Jobs, processJob } from './jobs.mjs';
import { deliverSlack } from './slack.mjs';

const payload = { request_id: 'receipt-fixture', conversation_id: 'thread-fixture',
  question: 'How do I reset VPN?', context: '', sources: [],
  operator_answer: 'Use the IT portal.', slack: { channel: 'CFIXTURE', thread_ts: '1712.0001' } };
const receipt = { channel: 'CFIXTURE', message_ts: '1712.0002' };

test('default Slack delivery is blocked by the runtime test runner', async t => {
  // Keep the probe offline even if the test runner stops loading the guard.
  t.mock.method(AbortSignal, 'timeout', () => AbortSignal.abort());
  await assert.rejects(
    deliverSlack('a'.repeat(64), payload.slack, payload.operator_answer, { token: 'fixture-only' }),
    { message: 'Slack HTTP calls must be mocked in runtime tests' },
  );
});

test('acknowledged Slack reply survives a restart with its question and answer', async () => {
  const directory = await mkdtemp(join(tmpdir(), 'wingman-receipt-'));
  const path = join(directory, 'jobs.sqlite');
  let jobs = new Jobs(path);
  try {
    const job = jobs.submit(payload);
    const model = () => { throw new Error('Pinned answer must not call a model'); };
    await processJob(jobs, job, model, (id, target, text) => deliverSlack(id, target, text, {
      token: 'fixture-only', fetch: async (url, options) => {
        assert.equal(url, 'https://slack.com/api/chat.postMessage');
        assert.equal(options.headers.authorization, 'Bearer fixture-only');
        const body = JSON.parse(options.body);
        assert.equal(body.channel, 'CFIXTURE');
        assert.equal(body.thread_ts, '1712.0001');
        assert.equal(body.text, 'Use the IT portal.');
        assert.match(body.client_msg_id, /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-a[a-f0-9]{3}-[a-f0-9]{12}$/);
        return Response.json({ ok: true, channel: receipt.channel, ts: receipt.message_ts });
      },
    }));
    jobs.close();
    jobs = new Jobs(path);
    const saved = jobs.get(job.id);
    assert.equal(saved.status, 'done');
    assert.equal(saved.payload.question, payload.question);
    assert.equal(saved.result.answer, payload.operator_answer);
    assert.equal(saved.deliveries.length, 1);
    assert.deepEqual(saved.deliveries[0], { ...receipt, delivered_at: saved.deliveries[0].delivered_at });
    assert.ok(Number.isInteger(saved.deliveries[0].delivered_at));
    assert.equal(jobs.submit(payload).id, job.id);
    assert.deepEqual(jobs.submit(payload).deliveries, saved.deliveries);
    assert.equal(jobs.next(), undefined);
  } finally { jobs.close(); await rm(directory, { recursive: true, force: true }); }
});

test('failed delivery has no receipt and retry keeps the same client message ID', async () => {
  const jobs = new Jobs(':memory:');
  try {
    const job = jobs.submit(payload);
    const sent = [];
    const deliver = (id, target, text) => deliverSlack(id, target, text, {
      token: 'fixture-only', fetch: async (_url, options) => {
        sent.push(JSON.parse(options.body));
        return sent.length === 1 ? Response.json({ ok: false, error: 'ratelimited' }, { status: 429 })
          : Response.json({ ok: true, channel: receipt.channel, ts: receipt.message_ts });
      },
    });
    const model = () => { throw new Error('Pinned answer must not call a model'); };
    await processJob(jobs, job, model, deliver);
    assert.equal(jobs.get(job.id).status, 'delivering');
    assert.deepEqual(jobs.get(job.id).deliveries, []);
    jobs.db.prepare('UPDATE jobs SET retry_at=0').run();
    await processJob(jobs, jobs.next(), model, deliver);
    assert.equal(jobs.get(job.id).status, 'done');
    assert.equal(jobs.get(job.id).deliveries.length, 1);
    assert.deepEqual(sent[0], sent[1]);
  } finally { jobs.close(); }
});

test('duplicate acknowledgements are idempotent and distinct replies are retained', () => {
  const jobs = new Jobs(':memory:');
  try {
    const job = jobs.submit(payload);
    jobs.delivered(job.id, receipt);
    const first = jobs.get(job.id).deliveries[0];
    jobs.delivered(job.id, receipt);
    jobs.delivered(job.id, { ...receipt, message_ts: '1712.0003' });
    jobs.delivered(job.id, { channel: 'COTHER', message_ts: receipt.message_ts });
    const saved = jobs.get(job.id).deliveries;
    assert.equal(saved.length, 3);
    assert.deepEqual(saved[0], first);
    assert.deepEqual(saved.map(({ channel, message_ts }) => ({ channel, message_ts })), [
      receipt, { ...receipt, message_ts: '1712.0003' }, { channel: 'COTHER', message_ts: receipt.message_ts },
    ]);
  } finally { jobs.close(); }
});

test('receipt and completed state roll back together if the database update fails', () => {
  const jobs = new Jobs(':memory:');
  try {
    const job = jobs.submit(payload);
    jobs.generated(job.id, { answer: 'Saved' }, true);
    jobs.db.exec(`CREATE TRIGGER reject_completion BEFORE UPDATE OF status ON jobs
      WHEN NEW.status='done' BEGIN SELECT RAISE(ABORT, 'fixture failure'); END`);
    assert.throws(() => jobs.delivered(job.id, receipt), /fixture failure/);
    assert.equal(jobs.get(job.id).status, 'delivering');
    assert.deepEqual(jobs.get(job.id).deliveries, []);
    jobs.db.exec('DROP TRIGGER reject_completion');
    jobs.delivered(job.id, receipt);
    assert.equal(jobs.get(job.id).status, 'done');
    assert.equal(jobs.get(job.id).deliveries.length, 1);
  } finally { jobs.close(); }
});

test('a delivered generation failure retains its notification receipt and failed status', async () => {
  const jobs = new Jobs(':memory:');
  try {
    const job = jobs.submit({ ...payload, operator_answer: undefined });
    await processJob(jobs, job, () => { throw new Error('Fixture model failure'); }, async () => receipt);
    const saved = jobs.get(job.id);
    assert.equal(saved.status, 'failed');
    assert.equal(saved.result.generation_failed, true);
    assert.match(saved.result.answer, /couldn't complete/);
    assert.equal(saved.deliveries[0].message_ts, receipt.message_ts);
  } finally { jobs.close(); }
});

test('a successful API answer has no Slack delivery receipt', async () => {
  const jobs = new Jobs(':memory:');
  try {
    const job = jobs.submit({ ...payload, slack: undefined });
    await processJob(jobs, job, () => { throw new Error('No model'); }, () => { throw new Error('No Slack'); });
    assert.equal(jobs.get(job.id).status, 'done');
    assert.deepEqual(jobs.get(job.id).deliveries, []);
  } finally { jobs.close(); }
});

test('existing job databases gain receipt storage without losing history', async () => {
  const directory = await mkdtemp(join(tmpdir(), 'wingman-legacy-'));
  const path = join(directory, 'jobs.sqlite');
  const legacy = new DatabaseSync(path);
  legacy.exec(`CREATE TABLE jobs (
    id TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    result TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0,
    retry_at INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
  )`);
  const id = 'a'.repeat(64);
  legacy.prepare('INSERT INTO jobs(id,payload,status,result,created_at) VALUES(?,?,?,?,?)')
    .run(id, JSON.stringify(payload), 'done', JSON.stringify({ answer: 'Legacy answer' }), 1);
  legacy.close();
  const jobs = new Jobs(path);
  try {
    assert.equal(jobs.get(id).result.answer, 'Legacy answer');
    assert.deepEqual(jobs.get(id).deliveries, []);
    const newJob = jobs.submit({ ...payload, request_id: 'new-fixture' });
    jobs.delivered(newJob.id, receipt);
    assert.equal(jobs.get(newJob.id).deliveries[0].message_ts, receipt.message_ts);
    assert.deepEqual(jobs.get(id).deliveries, []);
  } finally { jobs.close(); await rm(directory, { recursive: true, force: true }); }
});

for (const invalid of [undefined, {}, { channel: 'CFIXTURE', message_ts: '' },
  { channel: '', message_ts: '1712.0002' }, { channel: 'CFIXTURE', message_ts: 1712.0002 }]) {
  test(`missing or invalid reply identity cannot complete delivery: ${JSON.stringify(invalid)}`, async () => {
    const jobs = new Jobs(':memory:');
    try {
      const job = jobs.submit(payload);
      await processJob(jobs, job, () => { throw new Error('No model'); }, async () => invalid);
      assert.equal(jobs.get(job.id).status, 'delivering');
      assert.match(jobs.get(job.id).error, /missing its message identity/);
      assert.deepEqual(jobs.get(job.id).deliveries, []);
    } finally { jobs.close(); }
  });
}
