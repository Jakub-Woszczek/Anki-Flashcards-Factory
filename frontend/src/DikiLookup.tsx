import { useEffect, useRef, useState } from 'react'
import type { LookupResult } from './types'

export function DikiLookup({ result, disabled, onLookup }: {
  result: LookupResult
  disabled: boolean
  onLookup: (word: string, headword?: string) => Promise<void>
}) {
  const [query, setQuery] = useState(result.word)
  const input = useRef<HTMLInputElement>(null)
  const focusedResult = useRef<LookupResult | null>(null)
  const choices = result.entryChoices?.length ? result.entryChoices : result.suggestions.length ? result.suggestions : result.relatedEntries ?? []

  useEffect(() => { setQuery(result.word) }, [result])
  useEffect(() => {
    if (disabled || focusedResult.current === result) return
    focusedResult.current = result
    input.current?.focus()
    input.current?.setSelectionRange(result.word.length, result.word.length)
  }, [result, disabled])

  return <section className="panel suggestion-panel" aria-busy={disabled} onKeyDown={(event) => { if (event.key === 'Enter' && (event.repeat || event.nativeEvent.isComposing)) event.preventDefault() }}>
    <p className="eyebrow">DIKI LOOKUP</p>
    <h2>{result.entryChoices?.length ? 'Choose an English headword' : result.suggestions.length ? 'Choose a spelling suggestion' : result.relatedEntries?.length ? 'Choose a related dictionary entry' : result.pageKind === 'collocation' ? 'Diki returned a collocation' : result.pageKind === 'unknown' ? 'Unrecognized Diki layout' : 'No English→Polish entry found'}</h2>
    {result.pageKind === 'collocation' ? <p className="muted">This is a collocation result, not a full dictionary entry.</p> : null}
    <form className="suggestion-edit" onSubmit={(event) => { event.preventDefault(); if (!disabled && query.trim()) void onLookup(query) }}>
      <input ref={input} aria-label="Diki lookup query" className="text-input" value={query} readOnly={disabled} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => { if (event.nativeEvent.isComposing || event.repeat) { if (event.key === 'Enter') event.preventDefault() } }} />
      <button className="button button--secondary" type="submit" disabled={disabled || !query.trim()}>Look up <kbd>Enter</kbd></button>
    </form>
    {choices.length ? <><p className="keyboard-hint">Tab to a choice · WASD / arrows to move · Enter to look up</p><div className="suggestion-list" data-keyboard-choices>
      {choices.map((choice) => <button key={choice} type="button" data-keyboard-choice disabled={disabled} onClick={() => void (result.entryChoices?.length ? onLookup(result.lookupQuery ?? result.word, choice) : onLookup(choice))}>{choice}</button>)}
    </div></> : <p className="muted">No alternative entries were provided. You can try another lookup or create a custom card.</p>}
  </section>
}
