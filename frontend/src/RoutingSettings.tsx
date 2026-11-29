import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import type { RoutingSettings } from './types'
import './RoutingSettings.css'

export function RoutingSettingsDialog({ onClose }: { onClose: () => void }) {
  const [settings, setSettings] = useState<RoutingSettings | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => { dialog.current?.showModal(); void load() }, [])

  async function load() {
    setError(null)
    try { setSettings(await api.get<RoutingSettings>('/backend/routing')) }
    catch (error) { setError(error instanceof Error ? error.message : 'Could not load routing') }
  }

  function change(model: string, value: string, source?: string) {
    if (!settings) return
    const deck = settings.decks.find((d) => d.id === Number(value))
    if (source) {
      const rules = { ...settings.sources[source] }
      if (deck) rules[model] = { deckId: deck.id, deckName: deck.name, missing: false }
      else delete rules[model]
      setSettings({ ...settings, sources: { ...settings.sources, [source]: rules } })
    } else if (deck) {
      setSettings({ ...settings, global: { ...settings.global, [model]: { deckId: deck.id, deckName: deck.name, missing: false } } })
    }
  }

  async function save() {
    if (!settings) return
    setSaving(true)
    setError(null)
    try {
      await api.put<RoutingSettings>('/backend/routing', {
        profile: settings.profile,
        revision: settings.revision,
        globalRules: Object.fromEntries(Object.entries(settings.global).map(([m, ref]) => [m, ref.deckId])),
        sourceRules: Object.fromEntries(Object.entries(settings.sources).map(([source, rules]) => [source,
          Object.fromEntries(Object.entries(rules).map(([m, ref]) => [m, ref.deckId])),
        ])),
      })
      onClose()
    } catch (error) { setError(error instanceof Error ? error.message : 'Could not save routing') }
    finally { setSaving(false) }
  }

  function rows(source?: string) {
    if (!settings) return null
    return settings.models.map((model) => {
      const ref = source ? settings.sources[source]?.[model] : settings.global[model]
      const inherited = settings.global[model]
      return <label className="routing-row" key={model}><span>{model}</span>
        <select aria-label={model} disabled={saving} value={ref?.deckId ?? (ref ? 'missing' : '')} onChange={(e) => change(model, e.target.value, source)}>
          {source ? <option value="">Use global default — {inherited?.deckName}</option> : null}
          {ref?.missing ? <option value={ref.deckId ?? 'missing'}>Missing: {ref.deckName}</option> : null}
          {settings.decks.map((deck) => <option key={deck.id} value={deck.id}>{deck.name}</option>)}
        </select>
      </label>
    })
  }

  return <dialog ref={dialog} className="routing-dialog" aria-labelledby="routing-title" onCancel={(event) => { if (saving) event.preventDefault(); else onClose() }}>
    <div className="panel__heading"><div><p className="eyebrow">ANKI DESTINATIONS</p><h2 id="routing-title">Default routing</h2></div><button className="tiny-button" disabled={saving} onClick={onClose}>Close</button></div>
    <p>New notes follow their note type. A source rule overrides the global default; a one-card override wins over both. Existing notes keep their decks.</p>
    {error ? <div className="inline-error" role="alert">{error}</div> : null}
    {settings ? <><p className="muted">Anki profile: {settings.profile}</p><h3>Global defaults</h3>{rows()}
      <h3>Source-specific overrides</h3><p>For example, send Fablehaven’s normal vocabulary to its book deck and let picture notes inherit the global picture deck.</p>
      {settings.sourceFiles.map((source) => <fieldset key={source}><legend>{source}</legend>{rows(source)}</fieldset>)}
    </> : <p>Reading Anki destinations…</p>}
    <div className="routing-actions"><button className="button button--secondary" disabled={saving} onClick={() => void load()}>Refresh decks and settings</button><button className="button button--primary" disabled={saving || !settings} onClick={() => void save()}>{saving ? 'Saving…' : 'Save routing'}</button></div>
  </dialog>
}
