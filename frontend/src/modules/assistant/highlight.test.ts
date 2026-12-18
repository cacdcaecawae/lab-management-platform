import { expect, it } from 'vitest'
import { highlight, type Kind } from './highlight'

const pick = (code: string, language: string, kind: Kind) =>
  highlight(code, language).filter(token => token.kind === kind).map(token => token.text)

it('keeps every character in order and leaves unknown languages plain', () => {
  const code = 'for i in range(3):  # 循环\n    print(f"第{i}次", 1e-3)\n'
  expect(highlight(code, 'python').map(token => token.text).join('')).toBe(code)
  expect(highlight(code, 'brainfuck')).toEqual([{ text: code }])
  expect(highlight(code, '')).toEqual([{ text: code }])
})

it('colours Python comments, strings with prefixes, numbers and keywords but not names that contain them', () => {
  const code = 'def f(x1):\n    """说明\n    多行"""\n    return x1 * 0x1F + 2.5  # 返回\nformat = r\'\\d\''
  expect(pick(code, 'py', 'keyword')).toEqual(['def', 'return'])
  expect(pick(code, 'python', 'string')).toEqual(['"""说明\n    多行"""', "r'\\d'"])
  expect(pick(code, 'python', 'number')).toEqual(['0x1F', '2.5'])
  expect(pick(code, 'python', 'comment')).toEqual(['# 返回'])
})

it('tells a MATLAB transpose from a string', () => {
  const code = "A = B' * C';\ns = 'it''s'; % 注释 'x'\nend"
  expect(pick(code, 'matlab', 'string')).toEqual(["'it''s'"])
  expect(pick(code, 'm', 'comment')).toEqual(["% 注释 'x'"])
  expect(pick(code, 'matlab', 'keyword')).toEqual(['end'])
})

it('handles JS and TS comments, template strings and keywords', () => {
  const code = 'const url = `a/${b}` // 地址\n/* 块\n注释 */ let n: number = 42'
  expect(pick(code, 'ts', 'comment')).toEqual(['// 地址', '/* 块\n注释 */'])
  expect(pick(code, 'javascript', 'string')).toEqual(['`a/${b}`'])
  expect(pick(code, 'js', 'keyword')).toEqual(['const', 'let'])
  expect(pick(code, 'js', 'number')).toEqual(['42'])
})

it('handles C and C++', () => {
  const code = '#include <stdio.h>\nint main() { printf("%d\\n", 10); return 0; } // 结束'
  expect(pick(code, 'c', 'keyword')).toEqual(['include', 'int', 'return'])
  expect(pick(code, 'cpp', 'string')).toEqual(['"%d\\n"'])
  expect(pick(code, 'c++', 'comment')).toEqual(['// 结束'])
})

it('only takes a shell # as a comment at the start of a word', () => {
  const code = 'if [ $# -gt 0 ]; then echo "${#a[@]}" http://x/y#z; fi # 结束'
  expect(pick(code, 'bash', 'comment')).toEqual(['# 结束'])
  expect(pick(code, 'sh', 'keyword')).toEqual(['if', 'then', 'fi'])
  expect(pick(code, 'shell', 'string')).toEqual(['"${#a[@]}"'])
})

it('colours JSON and lets an unfinished string run to the end while the answer arrives', () => {
  expect(pick('{"a": [1, -2.5e3, true, null]}', 'json', 'number')).toEqual(['1', '2.5e3'])
  expect(pick('{"a": [1, true, null]}', 'json', 'keyword')).toEqual(['true', 'null'])
  expect(pick('x = "未写完\ny = 1', 'python', 'string')).toEqual(['"未写完'])
  expect(pick('/* 未写完\nint x;', 'c', 'comment')).toEqual(['/* 未写完\nint x;'])
})
