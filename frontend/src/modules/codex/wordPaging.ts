// The part of docx-preview's document that decides where a page ends.
type Part = { type: string; children?: Part[]; text?: string; break?: string; pageBreakBefore?: boolean
  sectionProps?: { type?: string }; props?: { type?: string } }
type WordDocument = { documentPart: { body: Part }; parts: { rootElement?: Part }[] }

const count = (part: Part): number => (part.children ?? []).reduce((sum, child) => sum + count(child), 1)

// Turns the page between two blocks: where Word did when it last saved the file, and before a section that asks for it.
// The library itself would split a paragraph, and its number with it, or take every section for a new page.
export function paginate(document: WordDocument) {
  const body = document.documentPart.body
  const sections = [...body.children!.flatMap(block => block.sectionProps ?? []), body.props]
  const blocks: Part[] = []
  // blank: nothing stands on the page yet, so it cannot be turned again.
  let pages = 1, section = 0, turn = false, blank = true
  for (const block of body.children!) {
    let saved = false, filled = false
    const read = (part: Part) => {
      if (part.break === 'lastRenderedPageBreak') {
        part.break = undefined
        if (filled) turn = true // in the middle of a paragraph: after it
        else saved = true
      } else if (part.break === 'page') {
        pages++
        turn = false
        blank = true
      } else if (part.text || /drawing|image|vml|table|mml/i.test(part.type)) {
        filled = true
        blank = false
      }
      if (part.type !== 'table') part.children?.forEach(read)
    }
    const before = turn, empty = blank
    turn = false
    read(block)
    if ((before || saved) && !empty) {
      pages++
      if (block.type === 'paragraph') block.pageBreakBefore = true
      else blocks.push({ type: 'paragraph', children: [{ type: 'run', children: [{ type: 'break', break: 'page' }] }] })
    }
    blocks.push(block)
    if (block.sectionProps && sections[++section]?.type !== 'continuous') turn = true
  }
  body.children = blocks
  // Each page repeats the headers and footers: a small file can ask for millions of elements.
  const repeated = document.parts.filter(part => /^(?:header|footer)$/.test(part.rootElement?.type ?? ''))
  if (count(body) + pages * repeated.reduce((sum, part) => sum + count(part.rootElement!), 0) > 200_000) throw Error()
}
