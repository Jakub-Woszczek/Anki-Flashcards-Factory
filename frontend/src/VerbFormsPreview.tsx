import './VerbFormsPreview.css'

export function VerbFormsPreview({ value, issues = [] }: { value?: string; issues?: string[] }) {
  // Generated local media filenames are remapped to the verified cache endpoint.
  // The same closed section and manual play buttons are used in Anki and preview.
  const html = (value ?? '').replace(
    /(<audio preload="none" src=")verb-([a-f0-9]{64})\.mp3(")/g,
    '$1/backend/verb-audio/$2$3',
  )
  return <>
    {html ? <div className="verb-forms-preview" dangerouslySetInnerHTML={{ __html: html }} /> : null}
    {issues.length ? <p className="muted" role="status">Verb forms: {issues.map((issue) => issue.replaceAll('_', ' ')).join('; ')}. Details are recorded in the local verb-form log.</p> : null}
  </>
}
