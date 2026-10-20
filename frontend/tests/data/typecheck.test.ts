import ts from 'typescript'
import { describe, expect, it } from 'vitest'

const ROOT = ts.sys.getCurrentDirectory()

function diagnostics(): string[] {
  const host = { ...ts.sys, onUnRecoverableConfigFileDiagnostic: () => undefined }
  const config = ts.getParsedCommandLineOfConfigFile(`${ROOT}/tsconfig.json`, undefined, host)
  if (config === undefined) {
    return ['tsconfig.json is not readable']
  }
  const tests = ts.sys.readDirectory(`${ROOT}/tests/data`, ['.ts', '.tsx'])
  const program = ts.createProgram([...config.fileNames, ...tests], config.options)
  return ts.getPreEmitDiagnostics(program).map((found) => {
    const where = found.file ? `${found.file.fileName}:${found.file.getLineAndCharacterOfPosition(found.start ?? 0).line + 1}` : ''
    return `${where} ${ts.flattenDiagnosticMessageText(found.messageText, '\n')}`
  })
}

describe('data tests', () => {
  it('type-check together with the app, which tsc -b does not do for tests', () => {
    expect(diagnostics()).toEqual([])
  }, 60_000)
})
