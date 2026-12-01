import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fork } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { Jobs } from './jobs.mjs';

test('feedback review returns the latest 50 distinct jobs in stable order', t => {
  const jobs = new Jobs(':memory:');
  t.after(() => jobs.close());
  const clock = t.mock.method(Date, 'now', () => 0);
  const ids = [];
  for (let i = 0; i < 51; i++) {
    clock.mock.mockImplementation(() => Math.min(i, 49));
    const job = jobs.submit({
      request_id: `answer-${i}`,
      question: `Question ${i}`,
      ...(i === 0 && { slack: { channel: 'CRETRIEVAL' } }),
    });
    const receipt = { channel: 'CFIXTURE', message_ts: `${i}.0001` };
    jobs.generated(job.id, { answer: `Answer ${i}` }, true);
    jobs.delivered(job.id, receipt);
    assert.equal(jobs.recordSlackFeedback({ ...receipt, user_id: 'UREACTOR', reaction: '-1' }), true);
    ids.push(job.id);
  }
  const expected = [...ids.slice(49).sort(), ...ids.slice(1, 49).reverse()];
  const items = jobs.recentDownvotedAnswers();
  assert.deepEqual(items.map(item => item.id), expected);
  assert.ok(items.every(item => item.channel_id === null));
  assert.deepEqual(jobs.recentDownvotedAnswers('CRETRIEVAL').map(item => item.id), [ids[0]]);
  assert.deepEqual(jobs.recentDownvotedAnswers('CFIXTURE'), []);
});

for (const [provider, model] of [['openai', 'gpt-4.1'], ['mimo', 'mimo-v2.6-flash']]) {
test(`runtime starts with ${provider} catalog and protects job and feedback routes`, { timeout: 10000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), 'wingman-server-'));
  const path = join(directory, 'jobs.sqlite');
  const jobs = new Jobs(path);
  const job = jobs.submit({ request_id: 'fixture-receipt', conversation_id: 'fixture-thread',
    question: 'Fixture question', context: '', sources: [], slack: { channel: 'CRETRIEVAL' } });
  const result = { answer: 'Fixture answer', sources: [], confidence: 'high' };
  jobs.generated(job.id, result, true);
  jobs.delivered(job.id, { channel: 'CFIXTURE', message_ts: '1712.0002' });
  const deliveries = jobs.get(job.id).deliveries;
  const apiJob = jobs.submit({ request_id: 'fixture-api', conversation_id: 'fixture-api',
    question: 'Fixture API question', context: '', sources: [] });
  jobs.generated(apiJob.id, result, false);
  const failure = jobs.submit({ ...job.payload, request_id: 'fixture-failure' });
  jobs.generated(failure.id, { ...result, generation_failed: true }, true);
  jobs.delivered(failure.id, { channel: 'CFIXTURE', message_ts: '1712.0003' }, true);
  for (const request_id of ['ambiguous-1', 'ambiguous-2']) {
    const duplicate = jobs.submit({ ...job.payload, request_id });
    jobs.generated(duplicate.id, result, true);
    jobs.delivered(duplicate.id, { channel: 'CFIXTURE', message_ts: '1712.0004' });
  }
  // Simulate upgrading a database that already has delivery receipts.
  jobs.db.exec('DROP TABLE slack_feedback; DROP INDEX slack_deliveries_message;');
  jobs.close();
  const child = fork(new URL('./server.mjs', import.meta.url), [], {
    stdio: ['ignore', 'ignore', 'inherit', 'ipc'],
    env: { ...process.env, PI_PORT: '0', PI_HOST: '127.0.0.1', PI_DATA_DIR: directory,
      PI_RUNTIME_TOKEN: 'test-secret', PI_PROVIDER: provider, OPENROUTER_API_KEY: 'unused-test-key', OPENAI_API_KEY: '', LLM_MODEL: model },
  });
  try {
    const [{ port }] = await once(child, 'message');
    const url = `http://127.0.0.1:${port}`;
    assert.equal((await fetch(`${url}/health`)).status, 200);
    assert.equal((await fetch(`${url}/jobs`)).status, 401);
    assert.equal((await fetch(`${url}/jobs/${job.id}`)).status, 401);
    assert.equal((await fetch(`${url}/slack-feedback`)).status, 401);
    assert.equal((await fetch(`${url}/slack-feedback?channel_id=CRETRIEVAL`)).status, 401);
    const headers = { authorization: 'Bearer test-secret', 'content-type': 'application/json' };
    const review = async (query = '') => {
      const response = await fetch(`${url}/slack-feedback${query}`, { headers });
      assert.equal(response.status, 200);
      return response.json();
    };
    assert.deepEqual(await review(), { items: [] });
    assert.equal((await fetch(`${url}/jobs`, { method: 'POST', headers, body: '{}' })).status, 400);
    assert.equal((await fetch(`${url}/jobs`, { method: 'POST', headers, body: '{bad' })).status, 400);
    assert.equal((await fetch(`${url}/jobs/${'0'.repeat(64)}`, { headers })).status, 404);
    const inspected = await fetch(`${url}/jobs/${job.id}`, { headers });
    assert.equal(inspected.status, 200);
    assert.deepEqual(await inspected.json(), { id: job.id, status: 'done', result, error: null,
      deliveries, feedback: [] });
    assert.deepEqual((await (await fetch(`${url}/jobs/${apiJob.id}`, { headers })).json()).deliveries, []);
    const post = (body, auth = headers) => fetch(`${url}/slack-feedback`, {
      method: 'POST', headers: auth, body: JSON.stringify(body),
    });
    const reaction = { channel: 'CFIXTURE', message_ts: '1712.0002', user_id: 'UREACTOR', reaction: '-1' };
    assert.equal((await post(reaction, {})).status, 401);
    for (const invalid of [{ reaction: 'eyes' }, { user_id: ' ' }, { message_ts: 1712.0002 }]) {
      assert.equal((await post({ ...reaction, ...invalid })).status, 400);
    }
    for (const unmatched of [
      { channel: 'COTHER' },
      { message_ts: '1712.0001' },
      { message_ts: '1712.0003' },
      { message_ts: '1712.0004' },
    ]) {
      assert.deepEqual(await (await post({ ...reaction, ...unmatched })).json(), { recorded: false });
    }
    const copies = await Promise.all(Array.from({ length: 3 }, async () => (await post(reaction)).json()));
    assert.equal(copies.filter(copy => copy.recorded).length, 1);
    assert.deepEqual(await (await post({ ...reaction, reaction: '+1' })).json(), { recorded: true });
    assert.deepEqual(await (await post({ ...reaction, user_id: 'UOTHER' })).json(), { recorded: true });
    const positiveOnly = new Jobs(path);
    try {
      const liked = positiveOnly.submit({ ...job.payload, request_id: 'fixture-liked' });
      positiveOnly.generated(liked.id, result, true);
      positiveOnly.delivered(liked.id, { channel: 'CFIXTURE', message_ts: '1712.0005' });
    } finally {
      positiveOnly.close();
    }
    assert.deepEqual(await (await post({ ...reaction, message_ts: '1712.0005', reaction: '+1' })).json(),
      { recorded: true });
    const { feedback } = await (await fetch(`${url}/jobs/${job.id}`, { headers })).json();
    assert.ok(feedback.every(entry => Number.isInteger(entry.recorded_at)));
    assert.deepEqual(feedback.map(({ recorded_at, ...entry }) => entry), [
      reaction, { ...reaction, reaction: '+1' }, { ...reaction, user_id: 'UOTHER' },
    ]);
    const expectedReview = { items: [{
      id: job.id, question: 'Fixture question', answer: 'Fixture answer', channel_id: 'CRETRIEVAL',
      thumbs_down_count: 2,
      last_thumbs_down_at: Math.max(...feedback.filter(entry => entry.reaction === '-1').map(entry => entry.recorded_at)),
    }] };
    assert.deepEqual(await review(), expectedReview);
    assert.deepEqual(await review('?channel_id=%20CRETRIEVAL%20'), expectedReview);
    assert.deepEqual(await review('?channel_id=CFIXTURE'), { items: [] });
    for (const query of ['?channel_id=%20', '?channel_id=CRETRIEVAL&channel_id=CFIXTURE']) {
      assert.equal((await fetch(`${url}/slack-feedback${query}`, { headers })).status, 400);
    }
    const reopened = new Jobs(path);
    try {
      assert.deepEqual(reopened.feedback(job.id).map(entry => ({ ...entry })), feedback);
      assert.equal(reopened.recordSlackFeedback(reaction), false);
    } finally {
      reopened.close();
    }
  } finally {
    const exited = once(child, 'exit');
    child.kill('SIGTERM');
    await exited;
    await rm(directory, { recursive: true, force: true });
  }
});

}
