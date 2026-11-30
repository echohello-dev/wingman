# Operator rules

Operator rules pin an approved answer to a question pattern. When a rule
fires, Wingman returns the canned response straight away, without retrieval
or a generated answer. Use them when the generic answer is wrong or stale
and the correct wording is known.

A rule can opt into retrieval with `include_context`, which keeps the approved
wording but summarises it with live source data instead of returning the
canned text on its own.

Rules are checked on the `/api/ask` path through `RAGEngine.generate_response`
and on the Slack submit path through `RAGEngine.submit_slack` in
[backend/app/rag.py](../backend/app/rag.py). Slack's pinned answers use the Pi
outbox for delivery without model generation. The matcher lives in
[backend/app/rules.py](../backend/app/rules.py).

## Configure

Set one of these in `.env`. The file wins when both are set. With neither
set, or with an empty value, rules are a no-op.

```bash
# Inline JSON
OPERATOR_RULES_JSON=[{"id":"vpn-reset","keywords":["reset vpn"],"response":"Use the IT portal to reset VPN access."}]

# Or a JSON file with the same list shape
OPERATOR_RULES_FILE=/path/to/operator-rules.json
```

## Rule shape

| Field | Required | Notes |
| --- | --- | --- |
| `id` | yes | Short unique name, reported in the response sources |
| `keywords` | yes | One or more patterns; any one can fire the rule |
| `response` | yes | The exact answer returned |
| `match_type` | no | `contains` (default), `exact` or `regex` |
| `priority` | no | Higher wins first; config order breaks ties. Default 0 |
| `enabled` | no | Set `false` to park a rule without deleting it. Default true |
| `include_context` | no | Set `true` to summarise the approved answer with retrieved context. Default false |

Matching is case-insensitive. `contains` checks whether the pattern appears
anywhere in the question, `exact` needs the whole question to equal the
pattern, and `regex` treats the pattern as a regular expression searched
against the question.

## Example

```json
[
  {
    "id": "vpn-reset",
    "keywords": ["reset vpn", "vpn password"],
    "response": "Use the IT portal at https://it.example.com/vpn to reset VPN access.",
    "priority": 10
  },
  {
    "id": "office-hours",
    "keywords": ["office hours"],
    "match_type": "exact",
    "response": "The support desk runs 9am to 5pm, Monday to Friday."
  }
]
```

## Failure behaviour

A rule with a missing id, no usable keywords, an empty response, an unknown
match type, a non-integer priority, a non-boolean `include_context` or a bad
regex is logged and skipped. Invalid JSON, a missing file or a non-list config
loads as no rules. Bad config never stops the backend from starting.

## Combine a rule with retrieved context

A rule whose answer depends on current facts should set `include_context`.
The rule keeps its approved wording, but the answer is no longer returned
verbatim. Wingman retrieves chunks for the question, sends the approved answer
alongside the retrieved context, and the Pi runtime summarises the two
together.

```json
[
  {
    "id": "vpn-reset",
    "keywords": ["reset vpn"],
    "response": "Use the IT portal to reset VPN access.",
    "include_context": true
  }
]
```

With `include_context` false or absent, behaviour is unchanged: the rule
matches, the approved answer is returned on its own, and no retrieval or model
call happens. With it true:

- the backend retrieves chunks with the usual channel scope, so a rule only
  draws on sources the question's channel can see
- the approved answer travels to the runtime as guidance rather than as the
  finished reply, and the runtime is told to keep its wording and add only the
  relevant details from the retrieved context
- the response sources list the rule first, followed by the retrieved sources
- the Slack submit path behaves the same way as the API path, so a pinned
  answer with context still flows through the Pi outbox for durable delivery

A rule with `include_context` set to anything other than a boolean is skipped
at load time, so a typo leaves the rule out rather than silently changing how
it answers.

Retrieval and generation can still fail for a rule that asks for context. The
rule's approved answer is the fallback content, not a guaranteed output, so
pin a rule with `include_context` only when its wording holds up alongside
live source data.

## Preview the winning rule

Open `Operator rules` in the dashboard, enter a question and select
`Preview rule`. A match shows the rule ID, match type, matched pattern, priority and
approved response. An unmatched question is shown separately from a failed
request, which can be retried. Editing the question clears the old result.

`POST /api/rules/preview` uses the backend's loaded matcher to show which rule
would answer a question. It does not retrieve chunks, generate an answer,
submit a Pi job, write to the database or send a Slack message. An unmatched
question returns a null match without falling back to generation.

```sh
curl -sS http://localhost:8000/api/rules/preview \
  -H 'Content-Type: application/json' \
  -d '{"question":"How do I RESET VPN access?"}'
```

With the example rules above, the response is:

```json
{
  "question": "How do I RESET VPN access?",
  "match": {
    "rule_id": "vpn-reset",
    "match_type": "contains",
    "matched_keyword": "reset vpn",
    "priority": 10,
    "response": "Use the IT portal at https://it.example.com/vpn to reset VPN access."
  }
}
```

The winner follows the existing priority, config-order and enabled-rule policy.
The response preserves the approved answer's formatting. Surrounding question
whitespace is trimmed; missing, blank and non-string questions return HTTP 422
before matching. No match returns HTTP 200 with `"match": null`. Matcher failures
return HTTP 503 with a generic detail rather than configuration internals.

Rules are loaded once per process. Preview does not reload a file or validate
unsaved configuration. Restart both backend and bot after changing the rule
configuration; a backend preview cannot confirm what a separately running bot
has loaded. For Slack mentions, preview the question after removing the bot
mention, as the handler does before matching.

Like the other management endpoints, preview has no built-in authentication.
Keep it behind trusted access controls: it returns the full approved answer
and the pattern that matched, which can contain internal information. It
does not evaluate source permissions or whether the answer is still correct.

## Current limits

Preview does not show the `include_context` flag, and it inspects the current
deterministic winner only. It does not list shadowed rules or change matching
policy. A rule that asks for context has no per-rule retrieval tuning or
source selection: it uses the same top-k, distance cutoff and channel scope
as any other question.
