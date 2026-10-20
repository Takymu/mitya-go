export function matchesSetting(query: string, ...text: string[]): boolean {
  const words = query.trim().toLocaleLowerCase().split(/\s+/)
  const content = text.join(' ').toLocaleLowerCase()
  return words.every((word) => content.includes(word))
}
