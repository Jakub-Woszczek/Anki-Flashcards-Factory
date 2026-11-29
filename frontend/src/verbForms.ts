import type { Translation } from './types'

export const VERB_MODEL = 'Basic [reverse+audio+verb_forms]'

export function hasSelectedVerbForms(groups: Translation[][] = []) {
  const signatures = new Set<string>()
  for (const group of groups) {
    for (const item of group) {
      if (item.selected && !item.isBreak && item.original === item.value && item.source?.forms.length) {
        signatures.add(JSON.stringify(item.source.forms))
      }
    }
  }
  return signatures.size === 1
}
