'use client'

import { useEffect, useRef, useState } from 'react'
import { previewOperatorRule, type OperatorRulePreview } from '@/lib/api'

export default function OperatorRulesPanel() {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<OperatorRulePreview | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)

  useEffect(() => () => request.current?.abort(), [])

  async function preview() {
    if (!question.trim() || request.current) return
    const controller = new AbortController()
    request.current = controller
    setLoading(true)
    setResult(null)
    setError('')
    try {
      const data = await previewOperatorRule(question, controller.signal)
      if (!controller.signal.aborted) setResult(data)
    } catch {
      if (!controller.signal.aborted) {
        setError('Could not preview operator rules. Check the backend is running and try again.')
      }
    } finally {
      if (!controller.signal.aborted) {
        request.current = null
        setLoading(false)
      }
    }
  }

  return (
    <section aria-label="Operator rule preview" className="max-w-4xl mx-auto bg-white rounded-xl shadow-lg p-6 sm:p-8">
      <h2 className="text-2xl font-semibold text-gray-800">Preview operator rules</h2>
      <p className="text-gray-600 mt-2">
        See which loaded rule would answer a question without generating an answer or sending a Slack message.
      </p>
      <p className="text-sm text-gray-600 mt-2">
        Preview uses the backend&apos;s loaded configuration. Restart backend and bot after changing rules;
        preview cannot confirm which rules a separately running bot has loaded.
      </p>
      <form className="mt-6 space-y-4" onSubmit={(event) => { event.preventDefault(); void preview() }}>
        <div>
          <label htmlFor="rule-question" className="block font-medium text-gray-800 mb-2">Question</label>
          <textarea id="rule-question" required rows={3} value={question} disabled={loading}
            aria-describedby="rule-question-help"
            onChange={(event) => { setQuestion(event.target.value); setResult(null); setError('') }}
            className="w-full rounded-lg border border-gray-300 px-4 py-3 text-gray-800 focus:ring-2 focus:ring-primary-500 disabled:bg-gray-50" />
          <p id="rule-question-help" className="text-sm text-gray-600 mt-2">For a Slack mention, remove the bot mention from the question first.</p>
        </div>
        <button type="submit" disabled={loading || !question.trim()}
          className="bg-primary-600 hover:bg-primary-700 text-white font-semibold py-3 px-6 rounded-lg disabled:bg-gray-400 disabled:cursor-not-allowed">
          {loading ? 'Checking rules...' : error ? 'Retry preview' : 'Preview rule'}
        </button>
      </form>

      <div aria-live="polite" className="mt-6">
        {loading && <p role="status" className="text-gray-600">Checking loaded rules...</p>}
        {error && <p role="alert" className="rounded-lg bg-red-50 p-4 text-red-700">{error}</p>}
        {!result && !loading && !error && <p className="text-gray-500">Submit a question to inspect its matching rule.</p>}
        {result && (
          <section aria-label="Rule preview result">
            <h3 className="font-semibold text-lg text-gray-800 break-words">{result.question}</h3>
            {result.match ? (
              <>
                <p role="status" className="text-gray-600 mt-4">A loaded operator rule matched.</p>
                <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-4 rounded-lg bg-gray-50 p-4 text-sm">
                  <div><dt className="text-gray-500">Rule ID</dt><dd className="text-gray-800 break-all mt-1">{result.match.rule_id}</dd></div>
                  <div><dt className="text-gray-500">Match type</dt><dd className="text-gray-800 mt-1">{result.match.match_type}</dd></div>
                  <div><dt className="text-gray-500">Matched pattern</dt><dd className="text-gray-800 whitespace-pre-wrap break-all mt-1">{result.match.matched_keyword}</dd></div>
                  <div><dt className="text-gray-500">Priority</dt><dd className="text-gray-800 mt-1">{result.match.priority}</dd></div>
                </dl>
                <h4 className="font-semibold text-gray-800 mt-6">Approved response</h4>
                <p className="text-gray-800 whitespace-pre-wrap break-words mt-2 rounded-lg bg-blue-50 p-4">{result.match.response}</p>
              </>
            ) : (
              <p role="status" className="text-gray-600 mt-4">No loaded operator rule matched. Try another question or check the configured patterns.</p>
            )}
          </section>
        )}
      </div>
    </section>
  )
}
