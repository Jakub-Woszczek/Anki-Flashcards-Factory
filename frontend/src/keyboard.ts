type Direction = 'up' | 'down' | 'left' | 'right'
type Box = { left: number; top: number; width: number; height: number }

export function navigationDirection(key: string): Direction | undefined {
  switch (key.toLowerCase()) {
    case 'w': case 'arrowup': return 'up'
    case 's': case 'arrowdown': return 'down'
    case 'a': case 'arrowleft': return 'left'
    case 'd': case 'arrowright': return 'right'
  }
}

export function isTypingTarget(target: EventTarget | null) {
  return target instanceof HTMLElement && (target.isContentEditable || Boolean(target.closest('textarea, select, input:not([type="checkbox"]):not([type="radio"]), [role="textbox"], [role="combobox"]')))
}

// Use the rendered positions, so wrapped choices and narrow screens work alike.
export function nextChoice(boxes: Box[], current: number, direction: Direction) {
  const origin = boxes[current]
  if (!origin) return -1
  const horizontal = direction === 'left' || direction === 'right'
  const forward = direction === 'right' || direction === 'down'
  const center = (box: Box) => horizontal ? box.left + box.width / 2 : box.top + box.height / 2
  const cross = (box: Box) => horizontal ? box.top + box.height / 2 : box.left + box.width / 2
  let best = -1
  let score = Infinity
  boxes.forEach((box, index) => {
    if (index === current) return
    const distance = (center(box) - center(origin)) * (forward ? 1 : -1)
    const offset = Math.abs(cross(box) - cross(origin))
    const sameRow = Math.abs(box.top - origin.top) < Math.min(box.height, origin.height) / 2
    if (distance <= 1 || (horizontal && !sameRow) || (!horizontal && sameRow)) return
    const candidate = distance + offset * 2
    if (candidate < score) { best = index; score = candidate }
  })
  return best
}

export function moveChoice(root: HTMLElement, key: string) {
  const direction = navigationDirection(key)
  if (!direction) return false
  const choices = Array.from(root.querySelectorAll<HTMLElement>('[data-keyboard-choice]:not(:disabled)'))
    .filter((element) => element.getClientRects().length > 0)
  if (!choices.length) return false
  const current = choices.indexOf(document.activeElement as HTMLElement)
  const next = current < 0 ? 0 : nextChoice(choices.map((element) => (element.closest('[data-keyboard-item]') ?? element).getBoundingClientRect()), current, direction)
  if (next >= 0) {
    choices[next].focus({ preventScroll: true })
    choices[next].scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
  return true
}
