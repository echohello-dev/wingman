// Keep the transport injectable so delivery can be verified without Slack access.
export async function deliverSlack(id, target, text, {
  token = process.env.SLACK_BOT_TOKEN, fetch = globalThis.fetch,
} = {}) {
  const response = await fetch('https://slack.com/api/chat.postMessage', {
    method: 'POST', signal: AbortSignal.timeout(30000),
    headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
    body: JSON.stringify({ channel: target.channel, thread_ts: target.thread_ts, text,
      // Stable UUID across delivery retries. Slack delivery remains at-least-once.
      client_msg_id: `${id.slice(0,8)}-${id.slice(8,12)}-4${id.slice(13,16)}-a${id.slice(17,20)}-${id.slice(20,32)}` }),
  });
  const body = await response.json();
  if (!response.ok || !body.ok) throw new Error(`Slack delivery failed: ${body.error || response.status}`);
  return { channel: body.channel, message_ts: body.ts };
}
