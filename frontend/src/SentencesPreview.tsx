import './SentencesPreview.css'

export function SentencesPreview({ value }: { value?: string }) {
  if (!value) return null
  return (
    <details className="sentences-preview">
      <summary>sentences</summary>
      <div dangerouslySetInnerHTML={{ __html: value }} />
    </details>
  )
}
