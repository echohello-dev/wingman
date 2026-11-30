import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fork } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { Jobs } from './jobs.mjs';

for (const [provider, model] of [['openai', 'gpt-4.1'], ['mimo', 'mimo-v2.6-flash']]) {
test(`runtime starts with ${provider} catalog and protects job routes`, { timeout: 10000 }, async () => {
  const directory = await mkdtemp(join(tmpdir(), 'wingman-server-'));
  const jobs = new Jobs(join(directory, 'jobs.sqlite'));
  const job = jobs.submit({ request_id: 'fixture-receipt', conversation_id: 'fixture-thread',
    question: 'Fixture question', context: '', sources: [], slack: { channel: 'CFIXTURE' } });
  const result = { answer: 'Fixture answer', sources: [], confidence: 'high' };
  jobs.generated(job.id, result, true);
  jobs.delivered(job.id, { channel: 'CFIXTURE', message_ts: '1712.0002' });
  const deliveries = jobs.get(job.id).deliveries;
  const apiJob = jobs.submit({ request_id: 'fixture-api', conversation_id: 'fixture-api',
    question: 'Fixture API question', context: '', sources: [] });
  jobs.generated(apiJob.id, result, false);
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
    const headers = { authorization: 'Bearer test-secret', 'content-type': 'application/json' };
    assert.equal((await fetch(`${url}/jobs`, { method: 'POST', headers, body: '{}' })).status, 400);
    assert.equal((await fetch(`${url}/jobs`, { method: 'POST', headers, body: '{bad' })).status, 400);
    assert.equal((await fetch(`${url}/jobs/${'0'.repeat(64)}`, { headers })).status, 404);
    const inspected = await fetch(`${url}/jobs/${job.id}`, { headers });
    assert.equal(inspected.status, 200);
    assert.deepEqual(await inspected.json(), { id: job.id, status: 'done', result, error: null, deliveries });
    assert.deepEqual((await (await fetch(`${url}/jobs/${apiJob.id}`, { headers })).json()).deliveries, []);
  } finally {
    const exited = once(child, 'exit');
    child.kill('SIGTERM');
    await exited;
    await rm(directory, { recursive: true, force: true });
  }
});

}
