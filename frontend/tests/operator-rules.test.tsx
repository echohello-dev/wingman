import { afterEach, expect, test } from 'bun:test'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import Home from '../app/page'
import type { OperatorRulePreview } from '../lib/api'

const originalFetch = globalThis.fetch
const requests: Array<{ body: unknown; signal?: AbortSignal | null }> = []
const fixture: OperatorRulePreview = {
  question: 'How do I reset VPN?',
  match: {
    rule_id: 'vpn-reset', match_type: 'contains', matched_keyword: 'reset vpn', priority: 0,
    response: 'Use the IT portal.\n\n  Keep your recovery code ready.',
  },
}

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
}

function mockApi(handler: () => Response | Promise<Response> = () => json(fixture)) {
  globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
    // Fail unexpected generation, retrieval or Slack requests.
    expect(new URL(String(input)).pathname).toBe('/api/rules/preview')
    expect(init?.method).toBe('POST')
    expect(init?.headers).toEqual({ 'Content-Type': 'application/json' })
    requests.push({ body: JSON.parse(String(init?.body)), signal: init?.signal })
    return handler()
  }) as typeof fetch
}

function openPreview() {
  render(<Home />)
  fireEvent.click(screen.getByRole('button', { name: 'Operator rules' }))
}

function question(value = fixture.question) {
  fireEvent.change(screen.getByLabelText('Question', { exact: true }), { target: { value } })
}

function submit() {
  fireEvent.click(screen.getByRole('button', { name: 'Preview rule' }))
}

afterEach(() => {
  cleanup()
  globalThis.fetch = originalFetch
  requests.length = 0
})

test('rule preview waits for a non-blank question and displays the winner and exact response', async () => {
  mockApi()
  openPreview()
  expect(requests).toEqual([])
  const button = screen.getByRole('button', { name: 'Preview rule' }) as HTMLButtonElement
  expect(button.disabled).toBe(true)
  question(' \n\t ')
  expect(button.disabled).toBe(true)
  question(`  ${fixture.question}\n`)
  submit()
  await screen.findByText('A loaded operator rule matched.')
  expect(requests.map((request) => request.body)).toEqual([{ question: fixture.question }])
  const results = within(screen.getByRole('region', { name: 'Rule preview result' }))
  expect(results.getByRole('heading', { name: fixture.question })).toBeTruthy()
  expect(results.getByText('vpn-reset')).toBeTruthy()
  expect(results.getByText('contains')).toBeTruthy()
  expect(results.getByText('reset vpn')).toBeTruthy()
  expect(results.getByText('0', { selector: 'dd' })).toBeTruthy()
  expect(results.getByText(/Use the IT portal/).textContent).toBe(fixture.match!.response)
})

test('rule preview distinguishes no match from errors without requesting a generated answer', async () => {
  mockApi(() => json({ question: fixture.question, match: null }))
  openPreview()
  question()
  submit()
  await screen.findByText(/No loaded operator rule matched/)
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText('Approved response')).toBeNull()
  expect(requests.length).toBe(1)
})

test('rule preview disables inputs and duplicate submissions during a pending request', async () => {
  let resolve!: (response: Response) => void
  mockApi(() => new Promise<Response>((done) => { resolve = done }))
  openPreview()
  question()
  submit()
  expect(screen.getByRole('status').textContent).toBe('Checking loaded rules...')
  expect((screen.getByLabelText('Question', { exact: true }) as HTMLTextAreaElement).disabled).toBe(true)
  expect((screen.getByRole('button', { name: 'Checking rules...' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.submit(screen.getByLabelText('Question', { exact: true }).closest('form')!)
  expect(requests.length).toBe(1)
  await act(async () => { resolve(json(fixture)) })
  expect((screen.getByRole('button', { name: 'Preview rule' }) as HTMLButtonElement).disabled).toBe(false)
})

test('rule preview hides service details and replaces an HTTP error with a successful retry', async () => {
  let fail = true
  mockApi(() => fail ? json({ detail: 'private config path' }, 503) : json(fixture))
  openPreview()
  question()
  submit()
  await screen.findByRole('alert')
  expect(screen.queryByText('private config path')).toBeNull()
  fail = false
  fireEvent.click(screen.getByRole('button', { name: 'Retry preview' }))
  await screen.findByText('A loaded operator rule matched.')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(requests.length).toBe(2)
})

test('rule preview reports network failure and clears errors and stale results on question edits', async () => {
  mockApi(() => Promise.reject(new Error('private network details')))
  openPreview()
  question()
  submit()
  await screen.findByRole('alert')
  question('Another question')
  expect(screen.queryByRole('alert')).toBeNull()
  mockApi()
  submit()
  await screen.findByText('A loaded operator rule matched.')
  question('Changed question')
  expect(screen.queryByRole('region', { name: 'Rule preview result' })).toBeNull()
  mockApi(() => json({ question: 'Changed question', match: null }))
  submit()
  await screen.findByText(/No loaded operator rule matched/)
  expect(screen.queryByText('vpn-reset')).toBeNull()
})

test('rule preview aborts on tab exit and ignores a late result after reopening', async () => {
  let resolveOld!: (response: Response) => void
  mockApi(() => new Promise<Response>((done) => { resolveOld = done }))
  openPreview()
  question()
  submit()
  fireEvent.click(screen.getByRole('button', { name: 'Ask Question' }))
  expect(requests[0].signal?.aborted).toBe(true)
  mockApi(() => json({ question: 'New question', match: null }))
  fireEvent.click(screen.getByRole('button', { name: 'Operator rules' }))
  question('New question')
  submit()
  await screen.findByText(/No loaded operator rule matched/)
  await act(async () => { resolveOld(json(fixture)) })
  expect(screen.queryByText('vpn-reset')).toBeNull()
  expect(screen.getByRole('heading', { name: 'New question' })).toBeTruthy()
})

test('rule preview renders question, patterns and approved response markup literally', async () => {
  const markup = '<script>alert("fixture")</script>'
  mockApi(() => json({ question: markup, match: {
    ...fixture.match!, rule_id: '<img src=x onerror=alert(1)>', match_type: 'regex',
    matched_keyword: '<a href="javascript:alert(1)">pattern</a>', priority: -10, response: markup,
  } }))
  openPreview()
  question(markup)
  submit()
  await screen.findByText('Approved response')
  const result = screen.getByRole('region', { name: 'Rule preview result' })
  expect(within(result).getAllByText(markup).length).toBe(2)
  expect(within(result).getByText('<img src=x onerror=alert(1)>')).toBeTruthy()
  expect(within(result).getByText('<a href="javascript:alert(1)">pattern</a>')).toBeTruthy()
  expect(within(result).getByText('-10', { selector: 'dd' })).toBeTruthy()
  expect(result.querySelector('script, img, a')).toBeNull()
})
