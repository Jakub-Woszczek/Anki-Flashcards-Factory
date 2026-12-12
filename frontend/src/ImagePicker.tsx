import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import type { ImageCandidate, ImageSearchResult } from './types'
import './ImagePicker.css'

type Provider = 'unsplash' | 'pixabay'
type Row = Partial<ImageSearchResult> & { loading?: boolean; error?: string }
type Rows = Record<Provider, Row>
const providers: Provider[] = ['unsplash', 'pixabay']
const emptyRows = (): Rows => ({ unsplash: {}, pixabay: {} })
const message = (error: unknown) => error instanceof Error ? error.message : 'Image request failed'

export function ImagePicker({ sessionId, entryId, word, selected, disabled, translationKey, beforeSearch, onSelect }: {
  sessionId: string
  entryId: string
  word: string
  selected?: ImageCandidate | null
  disabled: boolean
  translationKey: string
  beforeSearch: () => Promise<void>
  onSelect: (id: string | null) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [diki, setDiki] = useState<ImageCandidate[]>([])
  const [dikiLoading, setDikiLoading] = useState(true)
  const [dikiError, setDikiError] = useState('')
  const [retry, setRetry] = useState(0)
  const lastRetry = useRef(0)
  const [direct, setDirect] = useState<Rows>(emptyRows)
  const [assisted, setAssisted] = useState<Rows>(emptyRows)
  const [assistedQuery, setAssistedQuery] = useState('')
  const [queryLoading, setQueryLoading] = useState(false)
  const [selection, setSelection] = useState<string | null | undefined>(undefined)
  const [error, setError] = useState('')
  const started = useRef(false)
  const mounted = useRef(true)
  const dialog = useRef<HTMLElement>(null)
  const base = `/backend/sessions/${sessionId}/current/images`
  const busy = disabled || selection !== undefined
  const searching = providers.some((provider) => direct[provider].loading || assisted[provider].loading)
  const selectedDikiDoesNotMatch = selected?.provider === 'diki' && !dikiLoading && !dikiError &&
    !diki.some((candidate) => candidate.id === selected.id)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const controller = new AbortController()
    const retryRequested = retry !== lastRetry.current
    lastRetry.current = retry
    async function load(retryFailed: boolean) {
      try {
        const response = await api.post<{ candidates: ImageCandidate[] }>(base, { entryId, retry: retryFailed }, { signal: controller.signal })
        if (stopped) return
        setDiki(response.candidates)
        setDikiError('')
        const pending = response.candidates.some((item) => item.state === 'pending' || item.state === 'loading')
        setDikiLoading(pending)
        if (pending) timer = setTimeout(() => void load(false), 1000)
      } catch (requestError) {
        if (!stopped) { setDikiError(message(requestError)); setDikiLoading(false) }
      }
    }
    setDikiLoading(true)
    setDiki([])
    void load(retryRequested)
    return () => { stopped = true; controller.abort(); if (timer) clearTimeout(timer) }
  }, [base, entryId, retry, translationKey])

  useEffect(() => {
    if (!open) return
    const previous = document.activeElement as HTMLElement | null
    dialog.current?.focus()
    const keydown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) { event.preventDefault(); setOpen(false) }
      if (event.key !== 'Tab') return
      const elements = Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], [tabindex="0"]') ?? [])
      const first = elements[0], last = elements[elements.length - 1]
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
        event.preventDefault(); last?.focus()
      } else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
    }
    document.addEventListener('keydown', keydown)
    return () => { document.removeEventListener('keydown', keydown); previous?.focus() }
  }, [open, busy])

  async function search(queryId?: string) {
    const setter = queryId ? setAssisted : setDirect
    setter({ unsplash: { loading: true }, pixabay: { loading: true } })
    await Promise.all(providers.map(async (provider) => {
      try {
        const response = await api.post<ImageSearchResult>(`${base}/search`, { entryId, provider, queryId })
        if (mounted.current) setter((rows) => ({ ...rows, [provider]: response }))
      } catch (requestError) {
        if (mounted.current) setter((rows) => ({ ...rows, [provider]: { error: message(requestError) } }))
      }
    }))
  }

  function show() {
    setOpen(true)
    if (!started.current) { started.current = true; void search() }
  }

  async function askLlama() {
    setError('')
    setQueryLoading(true)
    try {
      await beforeSearch()
      const query = await api.post<{ id: string; query: string }>(`${base}/query`, { entryId })
      if (!mounted.current) return
      setAssistedQuery(query.query)
      await search(query.id)
    } catch (requestError) { if (mounted.current) setError(message(requestError)) }
    finally { if (mounted.current) setQueryLoading(false) }
  }

  async function choose(id: string | null) {
    setError('')
    setSelection(id)
    try {
      await onSelect(id)
      if (mounted.current) setOpen(false)
    } catch (requestError) { if (mounted.current) setError(message(requestError)) }
    finally { if (mounted.current) setSelection(undefined) }
  }

  function tiles(candidates: ImageCandidate[], isDiki = false) {
    return <div className="image-picker-grid">{candidates.map((candidate, index) => <article className={`image-picker-tile ${selected?.id === candidate.id ? 'image-picker-tile--selected' : ''}`} key={candidate.id}>
      <button type="button" aria-label={`Select ${candidate.provider} image ${index + 1}`} aria-pressed={selected?.id === candidate.id} disabled={busy || (isDiki && candidate.state !== 'ready')} onClick={() => void choose(candidate.id)}>
        {candidate.previewUrl ? <img src={candidate.previewUrl} alt={candidate.title} loading="lazy" /> : <span>{candidate.error || (candidate.state === 'error' ? 'Image unavailable' : 'Preparing image…')}</span>}
        <span className="image-picker-rank">{selection === candidate.id ? 'Preparing…' : selected?.id === candidate.id ? 'Selected' : `Choose ${index + 1}`}</span>
      </button>
      <small><a href={candidate.creatorUrl || candidate.sourceUrl} target="_blank" rel="noreferrer">{candidate.creator || candidate.provider}</a> · <a href={candidate.sourceUrl} target="_blank" rel="noreferrer">{candidate.provider === 'diki' ? 'Diki' : candidate.provider}</a></small>
    </article>)}</div>
  }

  function rows(values: Rows) {
    return providers.map((provider) => <section className="image-provider-row" key={provider}>
      <h3>{provider === 'unsplash' ? 'Unsplash' : 'Pixabay'}</h3>
      {values[provider].query ? <p className="muted">Query: <strong>{values[provider].query}</strong>{values[provider].cached ? ' · cached' : ''}</p> : null}
      {values[provider].loading ? <p role="status">Searching {provider}…</p> : values[provider].error ? <p className="inline-error" role="status">{values[provider].error}</p> : tiles(values[provider].candidates ?? [])}
      {!values[provider].loading && !values[provider].error && values[provider].candidates?.length === 0 ? <p className="muted">No matching images.</p> : null}
    </section>)
  }

  return <section className="panel image-authoring-panel">
    <div className="panel__heading"><div><p className="eyebrow">OPTIONAL IMAGE</p><h2>Picture for this word</h2></div><button className="button button--secondary" type="button" disabled={busy} onClick={show}>Add image / Search images</button></div>
    <p className="muted">Choose one image or continue without one. Saved images fit within 800 × 800 pixels.</p>
    {selected ? <div className="image-selected"><img src={selected.previewUrl ?? ''} alt="Selected image" /><div><strong>Image selected · {selected.width} × {selected.height}</strong>{selectedDikiDoesNotMatch ? <p role="status" className="inline-error">This picture doesn’t match the selected Polish translations. Remove or replace it before saving.</p> : null}<button className="text-button" type="button" disabled={busy} onClick={() => void choose(null)}>Remove image</button></div></div> : null}
    <h3>Diki vocabulary pictures</h3>
    {dikiLoading ? <p role="status" className="muted">Preparing Diki pictures…</p> : null}
    {dikiError ? <p role="status" className="inline-error">{dikiError}</p> : null}
    {!dikiLoading && !dikiError && diki.length === 0 ? <p className="muted">No direct Diki picture for the selected Polish translations.</p> : tiles(diki, true)}
    {dikiError || diki.some((item) => item.state === 'error') ? <button type="button" className="tiny-button" disabled={busy || dikiLoading} onClick={() => setRetry((value) => value + 1)}>Retry Diki pictures</button> : null}
    {error && !open ? <p className="inline-error" role="status">{error}</p> : null}
    {open ? <div className="image-picker-backdrop"><section className="image-picker-dialog" role="dialog" aria-modal="true" aria-labelledby="image-picker-title" tabIndex={-1} ref={dialog}>
      <header className="image-picker-header"><div><p className="eyebrow">CHOOSE ONE IMAGE · OPTIONAL</p><h2 id="image-picker-title">{word}</h2><p>Click a picture to select it for your draft. Create and continue saves it to Anki.</p></div><button className="button button--secondary" type="button" disabled={busy} onClick={() => setOpen(false)}>Close</button></header>
      {selected ? <p className="image-picker-current">One image is selected. Choosing another replaces it.</p> : null}
      {error ? <p role="status" className="inline-error">{error}</p> : null}
      {diki.length ? <section className="image-provider-row"><h3>Diki</h3>{tiles(diki, true)}</section> : null}
      <div className="image-picker-group"><h2>Direct search</h2>{providers.some((provider) => direct[provider].error) ? <button className="tiny-button" type="button" disabled={busy || searching} onClick={() => void search()}>Retry direct search</button> : null}</div>{rows(direct)}
      <div className="image-picker-assist"><button className="button button--secondary" type="button" disabled={busy || searching || queryLoading} onClick={() => void askLlama()}>{queryLoading ? 'Preparing local query…' : assistedQuery ? 'Try local Llama again' : 'Try a Llama-assisted query'}</button><p className="muted">Adds five more images from each provider, keeping the direct results.</p></div>
      {assistedQuery ? <><h2 className="image-picker-group">Local Llama search</h2><p>{assistedQuery}</p>{rows(assisted)}</> : null}
      <footer className="image-picker-footer"><button type="button" className="button button--secondary" disabled={busy} onClick={() => void choose(null)}>Use no image</button><button type="button" className="button button--primary" disabled={busy} onClick={() => setOpen(false)}>Done / Keep current choice</button></footer>
    </section></div> : null}
  </section>
}
