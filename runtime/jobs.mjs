import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';

export class Jobs {
  constructor(path) {
    this.db = new DatabaseSync(path);
    this.db.exec(`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;
      CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
        result TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0,
        retry_at INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS slack_deliveries (
        job_id TEXT NOT NULL REFERENCES jobs(id), channel TEXT NOT NULL,
        message_ts TEXT NOT NULL, delivered_at INTEGER NOT NULL,
        PRIMARY KEY (job_id, channel, message_ts)
      );
      CREATE INDEX IF NOT EXISTS slack_deliveries_message ON slack_deliveries(channel, message_ts);
      CREATE TABLE IF NOT EXISTS slack_feedback (
        job_id TEXT NOT NULL, channel TEXT NOT NULL, message_ts TEXT NOT NULL,
        user_id TEXT NOT NULL, reaction TEXT NOT NULL CHECK (reaction IN ('+1', '-1')),
        recorded_at INTEGER NOT NULL,
        PRIMARY KEY (job_id, channel, message_ts, user_id, reaction),
        FOREIGN KEY (job_id, channel, message_ts) REFERENCES slack_deliveries(job_id, channel, message_ts)
      )`);
  }
  recordSlackFeedback({ channel, message_ts, user_id, reaction }) {
    const matches = this.db.prepare(`SELECT d.job_id, j.status FROM slack_deliveries d
      JOIN jobs j ON j.id = d.job_id WHERE d.channel = ? AND d.message_ts = ? LIMIT 2`)
      .all(channel, message_ts);
    if (matches.length !== 1 || matches[0].status !== 'done') return false;
    const { changes } = this.db.prepare(`INSERT INTO slack_feedback
      (job_id, channel, message_ts, user_id, reaction, recorded_at) VALUES (?, ?, ?, ?, ?, ?)
      ON CONFLICT (job_id, channel, message_ts, user_id, reaction) DO NOTHING`)
      .run(matches[0].job_id, channel, message_ts, user_id, reaction, Date.now());
    return changes === 1;
  }
  feedback(id) {
    return this.db.prepare(`SELECT channel, message_ts, user_id, reaction, recorded_at FROM slack_feedback
      WHERE job_id = ? ORDER BY recorded_at, rowid`).all(id);
  }
  recentDownvotedAnswers(channelId = null) {
    return this.db.prepare(`SELECT j.id,
      json_extract(j.payload, '$.question') AS question,
      json_extract(j.result, '$.answer') AS answer,
      json_extract(j.payload, '$.slack.channel') AS channel_id,
      COUNT(*) AS thumbs_down_count,
      MAX(f.recorded_at) AS last_thumbs_down_at
      FROM slack_feedback f JOIN jobs j ON j.id = f.job_id
      WHERE f.reaction = '-1' AND j.status = 'done'
        AND (? IS NULL OR json_extract(j.payload, '$.slack.channel') = ?)
      GROUP BY j.id
      ORDER BY last_thumbs_down_at DESC, j.id
      LIMIT 50`).all(channelId, channelId);
  }
  submit(payload) {
    const id = createHash('sha256').update(payload.request_id).digest('hex');
    const previous = this.get(id);
    if (previous) {
      const old = previous.payload;
      if (old.question !== payload.question || old.conversation_id !== payload.conversation_id ||
          (old.operator_answer ?? null) !== (payload.operator_answer ?? null) ||
          (old.operator_summarise ?? false) !== (payload.operator_summarise ?? false) ||
          JSON.stringify(old.slack) !== JSON.stringify(payload.slack)) {
        throw Object.assign(new Error('Request ID reused for different input'), { statusCode: 409 });
      }
      return previous;
    }
    this.db.prepare('INSERT INTO jobs(id,payload,created_at) VALUES(?,?,?)')
      .run(id, JSON.stringify(payload), Date.now());
    return this.get(id);
  }
  get(id) {
    const row = this.db.prepare('SELECT * FROM jobs WHERE id=?').get(id);
    return row && {
      ...row, payload: JSON.parse(row.payload), result: row.result && JSON.parse(row.result),
      deliveries: this.db.prepare(`SELECT channel,message_ts,delivered_at FROM slack_deliveries
        WHERE job_id=? ORDER BY delivered_at,rowid`).all(id).map(row => ({ ...row })),
    };
  }
  next() {
    const row = this.db.prepare(`SELECT id FROM jobs WHERE status IN ('pending','delivering')
      AND retry_at<=? ORDER BY created_at, rowid LIMIT 1`).get(Date.now());
    return row && this.get(row.id);
  }
  generated(id, result, slack) {
    this.db.prepare('UPDATE jobs SET result=?,status=?,error=NULL WHERE id=?')
      .run(JSON.stringify(result), slack ? 'delivering' : 'done', id);
  }
  delivered(id, receipt, generationFailed = false) {
    if (!receipt || typeof receipt.channel !== 'string' || !receipt.channel.trim() ||
        typeof receipt.message_ts !== 'string' || !receipt.message_ts.trim()) {
      throw new Error('Slack acknowledgement is missing its message identity');
    }
    this.db.exec('BEGIN IMMEDIATE');
    try {
      this.db.prepare(`INSERT INTO slack_deliveries(job_id,channel,message_ts,delivered_at)
        VALUES(?,?,?,?) ON CONFLICT(job_id,channel,message_ts) DO NOTHING`)
        .run(id, receipt.channel, receipt.message_ts, Date.now());
      this.db.prepare('UPDATE jobs SET status=?,error=? WHERE id=?')
        .run(generationFailed ? 'failed' : 'done', generationFailed ? 'Generation failed' : null, id);
      this.db.exec('COMMIT');
    } catch (error) {
      this.db.exec('ROLLBACK');
      throw error;
    }
  }
  failed(id, error) {
    this.db.prepare("UPDATE jobs SET status='failed',error=? WHERE id=?").run(String(error), id);
  }
  deliveryFailed(id, error) {
    this.db.prepare(`UPDATE jobs SET attempts=attempts+1,error=?,retry_at=?,
      status=CASE WHEN attempts>=9 THEN 'delivery_failed' ELSE 'delivering' END WHERE id=?`)
      .run(String(error), Date.now() + 30000, id);
  }
  close() { this.db.close(); }
}

export async function processJob(jobs, job, answer, deliver) {
  if (!job.result) {
    try {
      // A pinned operator answer needs no model call. It still flows
      // through generated/delivered so Slack delivery retries persist.
      // A rule that asks for context keeps its approved wording but lets
      // the model summarise it with the retrieved source data.
      const pinned = typeof job.payload.operator_answer === 'string' && job.payload.operator_answer
        ? job.payload.operator_answer : null;
      job.result = pinned && !job.payload.operator_summarise
        ? { answer: pinned, sources: job.payload.sources ?? [], confidence: 'high' }
        : await answer(job.payload);
      jobs.generated(job.id, job.result, Boolean(job.payload.slack));
    } catch (error) {
      if (!job.payload.slack) {
        jobs.failed(job.id, error.message);
        return;
      }
      // Persist failure notification too: a restart must not strand the user.
      job.result = {
        answer: "I couldn't complete your question. Please try again.",
        sources: [], confidence: 'low', generation_failed: true,
      };
      jobs.generated(job.id, job.result, true);
    }
  }
  if (job.payload.slack) {
    try {
      const receipt = await deliver(job.id, job.payload.slack, job.result.answer);
      jobs.delivered(job.id, receipt, job.result.generation_failed);
    } catch (error) {
      jobs.deliveryFailed(job.id, error.message);
    }
  }
}
