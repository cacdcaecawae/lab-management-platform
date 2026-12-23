import { strToU8, zipSync } from 'fflate'
import { expect, it } from 'vitest'
import { checkWord, fileKind, preview } from './threadFiles'

function docx(body: string) {
  const xml = '<w:document xmlns:w="word"><w:body>' + body + '</w:body></w:document>'
  return new Uint8Array(zipSync({ 'unrelated/image.png': new Uint8Array(200), 'word/document.xml': strToU8(xml) }))
}

it('reads Word paragraphs and cells as inert text and rejects excessive or invalid markup', () => {
  const document = docx('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>波</w:t><w:t>场</w:t></w:r></w:p>' +
    '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>&lt;script&gt;</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
  expect(preview('报告.docx', document).paragraphs).toEqual([
    { text: '波场', heading: true }, { text: '<script>', rows: [['<script>']] },
  ])
  expect(() => preview('报告.docx', docx('<w:p>'))).toThrow()
  expect(() => preview('报告.docx', docx('<w:p><w:t>' + 'a'.repeat(3200000) + '</w:t></w:p>'))).toThrow()
})

it('keeps Word tabs, line breaks and paragraphs in cells without splitting formatted runs', () => {
  const file = docx('<w:p><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr>' +
    '<w:r><w:t>12</w:t><w:tab/><w:t>34</w:t><w:br/><w:t>5</w:t></w:r><w:r><w:t>6</w:t></w:r></w:p>' +
    '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>12</w:t></w:r></w:p><w:p><w:r><w:t>34</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
  const result = preview('数据.docx', file)
  expect(result.text).toBe('12\t34\n56\n12\n34')
  expect(result.paragraphs?.[1]?.rows).toEqual([['12\n34']])
})

it('keeps uneven table rows intact and does not present a partial table as complete', () => {
  const bytes = (text: string) => new Uint8Array(strToU8(text))
  expect(preview('a.csv', bytes('标题\n1,"2,3",4')).rows).toEqual([['标题'], ['1', '2,3', '4']])
  expect(preview('gbk.csv', Uint8Array.of(0xd6, 0xd0, 0x2c, 0xce, 0xc4)).rows).toEqual([['中', '文']])
  expect(preview('b.tsv', bytes('0\t1\n'.repeat(40000)))).toMatchObject({ rows: null, truncated: true })
})

function workbook(cells: string, target = '/xl/worksheets/sheet2.xml') {
  const sheets = '<sheet name="摘要" r:id="b"/><sheet name="数据" r:id="a"/><sheet name="隐藏" state="hidden" r:id="c"/>'
  const sheet = (rows: string) => strToU8('<worksheet><sheetData>' + rows + '</sheetData></worksheet>')
  return new Uint8Array(zipSync({
    'xl/workbook.xml': strToU8('<workbook xmlns:r="rel"><sheets>' + sheets + '</sheets></workbook>'),
    'xl/_rels/workbook.xml.rels': strToU8('<Relationships><Relationship Id="a" Target="worksheets/sheet1.xml"/>' +
      '<Relationship Id="b" Target="' + target + '"/></Relationships>'),
    'xl/sharedStrings.xml': strToU8('<sst><si><r><t>峰</t></r><r><t>值</t></r><rPh><t>fēngzhí</t></rPh></si></sst>'),
    'xl/worksheets/sheet1.xml': sheet('<row><c t="inlineStr"><is><t>&lt;script&gt;</t></is></c></row>'),
    'xl/worksheets/sheet2.xml': sheet(cells),
  }))
}

it('shows visible Excel sheets in workbook order, keeps coordinates and reads only saved formula values', () => {
  const data = workbook('<row r="2"><c r="A2" t="s"><v>0</v></c><c r="C2"><v>2.71</v></c></row>' +
    '<row><c t="b"><v>1</v></c><c><f>1+1</f><v>2</v></c><c><f>secret()</f></c></row>')
  expect(fileKind('实验.XLSX')).toBe('表格')
  expect(preview('实验.XLSX', data).sheets).toEqual([
    { name: '摘要', rows: [['', '', ''], ['峰值', '', '2.71'], ['TRUE', '2', '未缓存']], clipped: false },
    { name: '数据', rows: [['<script>']], clipped: false },
  ])
})

it('separates saved blank formulas from missing values and never appends phonetic guides', () => {
  const data = workbook('<row><c t="str"><f>IF(A2=0,"",A2)</f><v/></c><c t="str"><f>TEXT(A2,0)</f></c>' +
    '<c t="inlineStr"><is><t>测试</t><rPh><t>cèshì</t></rPh></is></c></row>')
  expect(preview('样例.xlsx', data).sheets?.[0]?.rows).toEqual([['', '未缓存', '测试']])
})

it('bounds sparse and malformed Excel data and never follows external paths', () => {
  const wide = workbook('<row><c><v>1</v></c><c r="AZ1"><v>2</v></c></row><row r="501"/>')
  expect(preview('a.xlsx', wide).sheets).toMatchObject([{ clipped: true, rows: [['1']] }, { name: '数据', clipped: false }])
  const long = workbook('<row><c><v>1</v></c></row><row r="501"><c><v>2</v></c></row>')
  expect(preview('a.xlsx', long).sheets?.[0]).toMatchObject({ clipped: true, rows: [['1']] })
  expect(() => preview('a.xlsx', workbook('<row r="9999999"/>'))).toThrow()
  expect(() => preview('a.xlsx', workbook('<row><c r="ZZZZ1"/></row>'))).toThrow()
  expect(() => preview('a.xlsx', workbook('<row><c t="s"><v>99</v></c></row>'))).toThrow()
  expect(() => preview('a.xlsx', workbook('', 'https://test.invalid/data.xml'))).toThrow()
  expect(preview('a.xlsx', workbook('', 'chartsheets/sheet1.xml')).sheets?.map(s => s.name)).toEqual(['数据'])
  expect(() => preview('a.xlsx', workbook('<row><c><v>' + '1'.repeat(1500000) + '</v></c></row>'))).toThrow()
})

it('refuses to lay out a Word file that unpacks to far more than its size', () => {
  const file = (parts: Record<string, Uint8Array>) => new Uint8Array(zipSync(parts))
  expect(() => checkWord(docx('<w:p/>'))).not.toThrow()
  expect(() => checkWord(file({ 'word/document.xml': new Uint8Array(9 * 1024 * 1024) }))).toThrow()
  expect(() => checkWord(file({ 'word/document.dat': new Uint8Array(9 * 1024 * 1024) }))).toThrow()
  expect(() => checkWord(file({ 'word/media/image1.png': new Uint8Array(81 * 1024 * 1024) }))).toThrow()
})
