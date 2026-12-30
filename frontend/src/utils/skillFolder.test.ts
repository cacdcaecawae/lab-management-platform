import { strToU8, unzipSync, zipSync } from 'fflate'
import { expect, it } from 'vitest'
import { packed, readSkillFolder, skillName } from './skillFolder'

const file = (path: string, data: string | Uint8Array<ArrayBuffer>) => ({ path, file: new File([data], path.split('/').at(-1)!) })
const MAIN = '\uFEFF---\r\nname: Weekly_Report PPT\r\ndescription: >-\r\n  按老师的要求\r\n  写周报\r\nlicense: MIT\r\n---\r\n\r\n# 步骤\r\n'

it('takes a folder apart: the header fills the form, the rest stays beside the text', async () => {
  const found = await readSkillFolder([
    file('周报/SKILL.md', MAIN), file('周报/scripts/make.py', 'print(1)'), file('周报/scripts/__pycache__/make.pyc', 'x'),
    file('周报/.DS_Store', 'x'), file('周报/examples/SKILL.md', '另一份'),
  ])
  expect([found.name, found.description, found.text]).toEqual(['weekly-report-ppt', '按老师的要求 写周报', '# 步骤\n'])
  expect(Object.keys(found.files).sort()).toEqual(['examples/SKILL.md', 'scripts/make.py'])
  const sent = unzipSync(new Uint8Array(await packed(found.files).arrayBuffer()))
  expect(new TextDecoder().decode(sent['scripts/make.py'])).toBe('print(1)')
})

it('reads quoted headers, and a text without one', async () => {
  const about = async (line: string) => (await readSkillFolder([file('a-b/SKILL.md', `---\n${line}\n---\nx`)])).description
  expect(await about('description: "写 \\"PPT\\"：三步"')).toBe('写 "PPT"：三步')
  expect(await about("description: 'it''s'")).toBe("it's")
  expect(await about('description: 用途：写周报\nversion: 1')).toBe('用途：写周报')
  const bare = await readSkillFolder([file('comsol-debug/SKILL.md', '# 排错\n---\n别的')])
  expect([bare.name, bare.description, bare.text]).toEqual(['comsol-debug', '', '# 排错\n---\n别的'])
  expect(['phase-ppt', '周报', 'A  b_', 'x'.repeat(57) + ' yz'].map(skillName)).toEqual(['ppt', '', 'a-b', 'x'.repeat(57)])
})

it('keeps UTF-8 filenames and decodes unmarked Windows GBK names in the same zip', async () => {
  const zip = zipSync({ 'ppt/SKILL.md': strToU8('正文'), 'ppt/xxxx.txt': strToU8('1'), 'ppt/µm.csv': strToU8('2') })
  const gbk = [0xc4, 0xa3, 0xb0, 0xe5] // 模板
  for (let i = 0; i < zip.length - 4; i++) if (zip.subarray(i, i + 4).every((b) => b === 0x78)) zip.set(gbk, i)
  const found = await readSkillFolder([file('下载.zip', new Uint8Array(zip))])
  expect([found.name, found.text, Object.keys(found.files)]).toEqual(['ppt', '正文', ['模板.txt', 'µm.csv']])
})

it('names the files that point at this computer or hold a key, and refuses what is no skill', async () => {
  const found = await readSkillFolder([
    file('s/SKILL.md', '保存到 D:\\backup\\周报'), file('s/ok.md', '见 https://example.com/a，比例 1:/2'),
    file('s/key.txt', 'sk-abcdefghijklmnopqrstuvwx'), file('s/mac.sh', 'cd /Users/li/skill'),
  ])
  expect(found.personal).toEqual(['SKILL.md', 'key.txt', 'mac.sh'])
  await expect(readSkillFolder([file('s/readme.md', 'x')])).rejects.toThrow('没有 SKILL.md')
  await expect(readSkillFolder([file('s/SKILL.md', new Uint8Array([0xd6, 0xd0, 0xce]))])).rejects.toThrow('UTF-8')
})
