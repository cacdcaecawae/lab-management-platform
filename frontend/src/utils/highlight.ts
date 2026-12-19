// Colours what students paste into a chat: comments, strings, numbers and keywords. Not a parser; an
// unclosed string or comment (an answer still arriving) runs to the end of the code.
export type Kind = 'comment' | 'string' | 'number' | 'keyword'
export type Token = { text: string; kind?: Kind }
type Language = { comment: RegExp; string: RegExp; keywords: string; word?: RegExp; transpose?: boolean }

const slashes = /\/\/.*|\/\*[\s\S]*?(?:\*\/|$)/
const quoted = /"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?/
const languages: Record<string, Language> = {
  python: {
    comment: /#.*/,
    string: /[rRbBuUfF]{0,2}(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)/,
    keywords: 'False None True and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return self try while with yield',
  },
  matlab: {
    comment: /%.*/,
    string: /"(?:""|[^"\n])*"?|'(?:''|[^'\n])*'?/,
    keywords: 'break case catch classdef continue else elseif end false for function global if methods otherwise parfor persistent properties return switch true try while',
    transpose: true,
  },
  js: {
    comment: slashes,
    string: /"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|`(?:\\[\s\S]|[^`\\])*`?/,
    keywords: 'abstract as async await break case catch class const continue debugger declare default delete do else enum export extends false finally for from function if implements import in instanceof interface let new null of private protected public readonly return static super switch this throw true try type typeof undefined var void while yield',
  },
  c: {
    comment: slashes,
    string: quoted,
    keywords: 'auto bool break case catch char class const constexpr continue default define delete do double else endif enum extern false float for if ifdef ifndef include inline int long namespace new nullptr private protected public return short signed sizeof static struct switch template this throw true try typedef typename union unsigned using virtual void volatile while',
  },
  shell: {
    comment: /#.*/,
    string: /'[^']*'?|"(?:\\[\s\S]|[^"\\])*"?/,
    keywords: 'case do done elif else esac export fi for function if in local return then until while',
    // A word runs to the next space or operator, so `$#`, `${#a[@]}` and `url#part` are not comments.
    word: /[^\s'"`;|&<>()]+/,
  },
  json: { comment: slashes, string: /"(?:\\.|[^"\\\n])*"?/, keywords: 'false null true' },
}
const aliases: Record<string, string> = {
  py: 'python', python3: 'python', m: 'matlab', octave: 'matlab',
  javascript: 'js', jsx: 'js', mjs: 'js', ts: 'js', typescript: 'js', tsx: 'js', vue: 'js',
  h: 'c', cpp: 'c', 'c++': 'c', cc: 'c', cxx: 'c', hpp: 'c', cuda: 'c', arduino: 'c',
  sh: 'shell', bash: 'shell', zsh: 'shell', console: 'shell', jsonc: 'json',
}
const number = /\b(?:0[xX][\da-fA-F]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)/
const kinds: Kind[] = ['comment', 'string', 'number']
const compiled = new Map<string, [RegExp, Set<string>]>()

export function highlight(code: string, language: string): Token[] {
  const name = aliases[language.toLowerCase()] ?? language.toLowerCase()
  const spec = languages[name]
  if (!spec) return [{ text: code }]
  if (!compiled.has(name)) {
    const parts = [spec.comment, spec.string, number, spec.word ?? /[A-Za-z_$][\w$]*/]
    compiled.set(name, [new RegExp(parts.map(p => '(' + p.source + ')').join('|'), 'g'), new Set(spec.keywords.split(' '))])
  }
  const [pattern, keywords] = compiled.get(name)!
  const tokens: Token[] = []
  const push = (text: string, kind?: Kind) => {
    const last = tokens.at(-1)
    if (!kind && last && !last.kind) last.text += text
    else if (text) tokens.push(kind ? { text, kind } : { text })
  }
  pattern.lastIndex = 0
  let at = 0
  for (let match = pattern.exec(code); match; match = pattern.exec(code)) {
    push(code.slice(at, match.index))
    const group = match.slice(1, 5).findIndex(Boolean)
    // MATLAB: a quote right after a value is the transpose operator, not a string.
    if (group === 1 && spec.transpose && match[0][0] === "'" && /[\w)\]}.']/.test(code[match.index - 1] ?? '')) {
      push("'")
      pattern.lastIndex = at = match.index + 1
      continue
    }
    push(match[0], group < 3 ? kinds[group] : keywords.has(match[0]) ? 'keyword' : undefined)
    at = pattern.lastIndex
  }
  push(code.slice(at))
  return tokens
}
