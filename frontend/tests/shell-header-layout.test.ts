import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const CSS = readFileSync(new URL('../src/shell/shell.css', import.meta.url), 'utf8')

describe('compact shell header', () => {
  it('shrinks the context picker before fixed actions and workspace tabs', () => {
    expect(CSS).toMatch(/\.sh-top-left > :not\(\.sh-chip-box\)\s*\{[^}]*flex-shrink:\s*0;/)
    expect(CSS).toMatch(/\.sh-chip-box\s*\{[^}]*flex-shrink:\s*1;/)
    expect(CSS).toMatch(/\.sh-chip-date\s*\{[^}]*min-width:\s*0;[^}]*overflow:\s*hidden;[^}]*text-overflow:\s*ellipsis;/)
    expect(CSS).toMatch(/\.sh-ws\s*\{[^}]*flex-shrink:\s*0;/)
  })

  it('reserves the status line so all workspace titles share one baseline', () => {
    expect(CSS).toMatch(/\.sh-ws-status\s*\{[^}]*min-height:/)
  })
})
